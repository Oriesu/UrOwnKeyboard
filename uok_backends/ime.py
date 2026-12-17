"""Native input methods: inventory and explicit GNOME Wayland source operations.

An IME is not an XKB symbols file. Only explicitly refresh the existing IBus service; never install packages,
intercept keys, write system registries or synthesize input here.
"""
from dataclasses import dataclass
import os
import re
import subprocess
import time
import json
from pathlib import Path

from . import gnome_wayland as bridge, system_xkb_install as system, profile_removal
from .session import is_gnome_wayland
from .result import ActivationResult
from .user_xkb import PublicationError


class IMEError(ValueError):
    pass


_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:+@-]{0,255}")


def valid_engine(engine):
    return isinstance(engine, str) and bool(_ID.fullmatch(engine)) and not engine.startswith("xkb:")


@dataclass(frozen=True)
class Engine:
    id: str
    label: str
    language: str


def parse_engines(text):
    """Parse IBus's standard CLI inventory, excluding ordinary XKB engines."""
    language = ""
    engines = {}
    for line in text.splitlines():
        if line.startswith("language:"):
            language = line.partition(":")[2].strip()
            continue
        if not line.startswith((" ", "\t")):
            continue
        engine, sep, label = line.strip().partition(" - ")
        if sep and valid_engine(engine):
            engines[engine] = Engine(engine, label.strip() or engine, language)
    return sorted(engines.values(), key=lambda e: (e.language.casefold(), e.label.casefold(), e.id))


def installed_engines():
    try:
        result = subprocess.run(["ibus", "list-engine"], text=True, capture_output=True,
                                timeout=5, env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise IMEError("No se pudo consultar IBus; comprueba que esté instalado y activo.") from exc
    if result.returncode:
        raise IMEError("IBus no confirmó el catálogo de motores: " + result.stderr.strip())
    return parse_engines(result.stdout)



def current_engine():
    """Read the real IBus engine without changing the session."""
    try:
        result = subprocess.run(["ibus", "engine"], text=True, capture_output=True,
                                timeout=2, env={**os.environ, "LC_ALL": "C"})
        value = result.stdout.strip()
        if result.returncode == 0 and _ID.fullmatch(value):
            return value
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def refresh_registry(expected=None):
    """Explicit, user-session-only native refresh; never kill or launch a daemon."""
    if not is_gnome_wayland():
        raise IMEError("La recarga protegida requiere GNOME Wayland.")
    sources = system.strict_gnome_sources()
    current = bridge.current_source()
    if sources is None or current not in sources or current[0] != "xkb":
        raise IMEError("Selecciona escritura normal antes de recargar IBus.")
    # IBus owns its registry. Refresh its user cache, then ask its supported
    # restart command to reload the service (no sudo, no process termination).
    for command in ("write-cache", "restart"):
        if system.strict_gnome_sources() != sources or bridge.current_source() != current:
            raise IMEError("La fuente cambió durante la recarga; repite desde escritura normal.")
        try:
            result = subprocess.run(["ibus", command], text=True, capture_output=True,
                                    timeout=20, env={**os.environ, "LC_ALL": "C"})
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise IMEError(f"No se pudo recargar IBus ({command}): {exc}") from exc
        if result.returncode:
            raise IMEError(f"IBus no confirmó {command}: " + (result.stderr or result.stdout).strip()
                           + ". Cierra sesión y vuelve a entrar.")
    # A successful restart command does not mean the new engine is live yet.
    for attempt in range(20):
        try:
            engines = installed_engines()
        except IMEError:
            engines = None
        observed_sources = system.strict_gnome_sources()
        observed_current = bridge.current_source()
        if observed_sources is not None and observed_sources != sources:
            raise IMEError("GNOME cambió sus fuentes durante la recarga; no se activará ningún método.")
        if observed_current is not None and observed_current != current:
            raise IMEError("La selección cambió durante la recarga; no se activará ningún método.")
        if (engines is not None and observed_sources == sources and observed_current == current
                and (expected is None or expected(engines))):
            return engines
        if attempt < 19:
            time.sleep(.25)
    raise IMEError("IBus todavía no confirma el catálogo solicitado. Cierra sesión y vuelve a entrar.")


def configured_engines():
    if not is_gnome_wayland():
        return []
    sources = system.strict_gnome_sources()
    if sources is None:
        raise IMEError("No se pudo verificar la lista de fuentes GNOME.")
    return [sid for kind, sid in sources if kind == "ibus" and valid_engine(sid)]


def inventory():
    """Include configured engines even if the native inventory is unavailable."""
    configured = configured_engines()
    try:
        engines = installed_engines()
        warning = ""
    except IMEError as exc:
        engines, warning = [], str(exc)
    known = {e.id for e in engines}
    rows = [(e, True, e.id in configured) for e in engines]
    rows.extend((Engine(sid, sid, ""), False, True) for sid in configured if sid not in known)
    return rows, warning


def _ready(engine):
    if not valid_engine(engine):
        raise IMEError("Identificador de motor IBus no válido.")
    if not is_gnome_wayland():
        raise IMEError("La gestión nativa de IME está habilitada por ahora solo en GNOME Wayland.")
    before = system.strict_gnome_sources()
    current = bridge.current_source()
    if before is None or current not in before:
        raise IMEError("No se pudo verificar la fuente activa de GNOME; no se realizaron cambios.")
    return before, current


def _confirm(target, present):
    for attempt in range(15):
        if bridge.has_input_source(*target) is present:
            return True
        if attempt < 14:
            time.sleep(.15)
    return False


def _normal_state_path():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "teclado-indicador/ime-normal-source.json"


def _remember_normal(source):
    from . import user_xkb
    path = _normal_state_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.parent.resolve() != path.parent:
            raise OSError("directorio redirigido")
        user_xkb.atomic_write(path, json.dumps(source).encode())
    except (OSError, PublicationError) as exc:
        raise IMEError("No se pudo guardar la distribución normal: " + str(exc)) from exc


def _last_normal(sources):
    try:
        from . import user_xkb
        data = user_xkb.read_file(_normal_state_path())
        value = tuple(json.loads(data)) if data else None
        if value in sources and value[0] == "xkb":
            return value
    except (OSError, ValueError, TypeError, PublicationError):
        pass
    return next((source for source in sources if source[0] == "xkb"), None)


def activate(engine):
    if isinstance(engine, str) and engine.startswith("m17n:t:uok-"):
        from . import composition as c, composition_native as native
        ident = engine.removeprefix("m17n:t:uok-")
        try:
            native.validate_activation(ident)
        except (c.CompositionError, OSError) as exc:
            raise IMEError(str(exc)) from exc
    before, current = _ready(engine)
    target = ("ibus", engine)
    if current[0] == "xkb":
        _remember_normal(current)
    if target not in before:
        add(engine)
    base = current if current[0] == "xkb" else _last_normal(before)
    if current[0] == "ibus":
        actual = ("xkb", bridge.ime_layout())
        if actual in before:
            base = actual
    if not base:
        raise IMEError("No hay distribución XKB normal que conservar.")
    result = bridge.activate_ime(engine, base[1])
    if not result.ok:
        raise IMEError(result.message + (": " + result.details if result.details else ""))
    for attempt in range(12):
        observed = current_engine()
        if observed == engine:
            _remember_engine(engine)
            return ActivationResult.ok_result("Motor IBus confirmado: " + engine
                                             + ". Comprueba su modo de escritura.")
        if attempt < 11:
            time.sleep(.2)
    raise IMEError("GNOME seleccionó " + engine + ", pero IBus informa: "
                   + (observed or "motor no verificable")
                   + ". Prueba otra vez o cierra sesión y vuelve a entrar.")


def deactivate():
    """Return to the last verified XKB source, without removing engines."""
    if not is_gnome_wayland():
        raise IMEError("La desactivación nativa requiere GNOME Wayland.")
    sources = system.strict_gnome_sources()
    current = bridge.current_source()
    if sources is None or current not in sources:
        raise IMEError("No se pudo verificar la fuente activa.")
    if current[0] == "xkb":
        return ActivationResult.ok_result("Escritura normal ya activa.")
    _remember_engine(current[1])
    target = ("xkb", bridge.ime_layout())
    if target not in sources:
        target = _last_normal(sources)
    if not target:
        raise IMEError("Añade una distribución XKB antes de desactivar el método de entrada.")
    result = bridge.activate_source(*target)
    if not result.ok:
        raise IMEError(result.message + (": " + result.details if result.details else ""))
    return ActivationResult.ok_result("Escritura normal: " + target[1])


def _change(engine, adding):
    before, current = _ready(engine)
    target = ("ibus", engine)
    if adding:
        if target in before:
            if bridge.has_input_source(*target) is not True:
                raise IMEError("El motor está configurado, pero GNOME no confirma que esté disponible.")
            return ActivationResult.ok_result("El motor ya está añadido.")
        if engine not in {e.id for e in installed_engines()}:
            raise IMEError("El motor no está instalado o IBus no lo anuncia.")
        after = before + [target]
    else:
        if target not in before:
            raise IMEError("El motor no está añadido a GNOME.")
        if current == target:
            raise IMEError("Selecciona otra fuente antes de quitar el motor activo.")
        after = [item for item in before if item != target]
        if not after:
            raise IMEError("No se puede quitar la última fuente.")
    if bridge.has_input_source(*target) is None:
        raise IMEError("El puente GNOME no ofrece comprobación de IME. Actualiza UOK y reinicia el indicador.")
    try:
        profile_removal._write_sources(before, after)
        if not _confirm(target, adding):
            raise IMEError("GNOME no confirmó el cambio de fuente.")
        observed = bridge.current_source()
        if system.strict_gnome_sources() != after or observed != current:
            raise IMEError("Las fuentes o la selección cambiaron durante la operación.")
    except (IMEError, PublicationError, OSError) as exc:
        # Revert only our exact change if no concurrent selection depends on it.
        if system.strict_gnome_sources() == after and bridge.current_source() == current:
            try:
                profile_removal._write_sources(after, before)
            except (PublicationError, OSError) as rollback:
                raise IMEError(f"{exc}; no se pudo restaurar la lista: {rollback}") from exc
        elif system.strict_gnome_sources() != before:
            raise IMEError(f"{exc}; no se revirtió la lista porque cambió la selección o el estado no es verificable.") from exc
        raise IMEError(str(exc)) from exc
    return ActivationResult.ok_result("Motor añadido." if adding else "Motor retirado de las fuentes; sigue instalado.")


def add(engine):
    return _change(engine, True)


def remove(engine):
    return _change(engine, False)


def _engine_path():
    return _normal_state_path().with_name("ime-last-engine.json")


def _remember_engine(engine):
    from . import user_xkb
    path = _engine_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        user_xkb.atomic_write(path, json.dumps(engine).encode())
    except (OSError, PublicationError):
        pass


def last_engine():
    try:
        from . import user_xkb
        engine = json.loads(user_xkb.read_file(_engine_path()) or "null")
        return engine if valid_engine(engine) else None
    except (OSError, ValueError, PublicationError):
        return None


def toggle(engine=None):
    current = bridge.current_source()
    if not current:
        raise IMEError("No se pudo verificar la fuente activa.")
    if current[0] == "ibus" and (engine is None or current[1] == engine):
        _remember_engine(current[1])
        return deactivate()
    engine = engine or last_engine()
    if not engine:
        raise IMEError("Selecciona primero un método de entrada en el gestor IME.")
    return activate(engine)


def change_layout(layout):
    """Change the XKB base without turning off the active composition engine."""
    before = system.strict_gnome_sources()
    current = bridge.current_source()
    if before is None or ("xkb", layout) not in before or current not in before:
        return ActivationResult.fail("No se pudo verificar el cambio de distribución.")
    if current[0] != "ibus":
        return bridge.activate_source("xkb", layout)
    result = bridge.activate_ime(current[1], layout)
    if not result.ok:
        return result
    try:
        _remember_normal(("xkb", layout))
    except IMEError as exc:
        return ActivationResult.fail(str(exc))
    return result
