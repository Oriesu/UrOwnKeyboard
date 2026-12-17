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



def gtk_ibus_module_available():
    """Positive evidence for Debian's GTK3 IBus module (not a system change)."""
    try:
        result = subprocess.run(["dpkg-query", "-W", "-f=${db:Status-Status}", "ibus-gtk3"],
                                text=True, capture_output=True, timeout=2)
        return result.returncode == 0 and result.stdout.strip() == "installed"
    except (OSError, subprocess.TimeoutExpired):
        return False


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



# Native property IDs, never a simulated keyboard shortcut. Only Anthy's
# contract has been identified so far; other engines keep their choices.
ANTHY_HIRAGANA = "InputMode.Hiragana"
ANTHY_LATIN = {"InputMode.Latin", "InputMode.WideLatin", "InputMode.WideLatinMode"}


def mode_description(engine, rows):
    if engine == "anthy" and rows:
        mode = next((row for row in rows if row["key"].startswith("InputMode.")
                     and row["type"] == "radio" and row["checked"]), None)
        if mode:
            return mode["label"] + (" · escritura latina" if mode["key"] in ANTHY_LATIN else "")
    return ""


def set_mode(engine, key):
    """Ask IBus via its properties and verify the resulting checked state."""
    if bridge.current_source() != ("ibus", engine) or current_engine() != engine:
        return False
    rows = bridge.ime_properties(engine) or []
    row = next((r for r in rows if r["key"] == key), None)
    if row is None:
        return False
    desired = not row["checked"] if row["type"] == "toggle" else True
    if row["checked"] == desired:
        return True
    if not bridge.set_ime_property(engine, key):
        return False
    for attempt in range(8):
        if bridge.current_source() != ("ibus", engine):
            return False
        observed = bridge.ime_properties(engine) or []
        if any(r["key"] == key and r["checked"] == desired for r in observed):
            return True
        if attempt < 7:
            time.sleep(.15)
    return False


def ensure_composition(engine):
    """On explicit activation, leave Anthy's direct Latin mode if advertised.

    Preserve an already chosen Kana/Hiragana mode. Unknown engines or
    unannounced properties are never guessed or modified.
    """
    if engine != "anthy":
        return ""
    rows = []
    for attempt in range(6):
        if bridge.current_source() != ("ibus", engine):
            return "La fuente cambió antes de confirmar el modo de escritura."
        rows = bridge.ime_properties(engine) or []
        if any(r["key"] == ANTHY_HIRAGANA for r in rows):
            break
        if attempt < 5:
            time.sleep(.15)
    active = next((r for r in rows if r["key"].startswith("InputMode.")
                   and r["type"] == "radio" and r["checked"]), None)
    if active and active["key"] not in ANTHY_LATIN:
        return "Modo: " + active["label"]
    target = next((r for r in rows if r["key"] == ANTHY_HIRAGANA and r["type"] == "radio"), None)
    if target and set_mode(engine, ANTHY_HIRAGANA):
        return "Modo de composición Hiragana confirmado."
    return "Motor seleccionado; modo de composición no confirmado. Elige Hiragana en Modo de escritura."


# Native, per-engine settings. The names come from the upstream schemas;
# do not clear conversion, candidate-selection or unrelated desktop shortcuts.
ANTHY_TOGGLES = {"on_off", "circle_input_mode", "latin_mode", "wide_latin_mode"}


def _without_anthy_toggles(bindings):
    return {key: ([] if key in ANTHY_TOGGLES else value)
            for key, value in bindings.items()}


def configure_native_shortcuts(engine):
    """Disable the engine's independent composition/Latin toggle, where supported.

    These are persistent user preferences (not an input event interceptor).
    Unknown engines are reported explicitly rather than claiming exclusivity.
    """
    table = bool(re.fullmatch(r"table:[A-Za-z0-9_.+-]+", engine))
    if engine not in {"anthy", "libpinyin", "libbopomofo"} and not table:
        return "Atajos internos de este motor aún no gestionados por UOK."
    try:
        from gi.repository import Gio, GLib
        source = Gio.SettingsSchemaSource.get_default()
        name = ("org.freedesktop.ibus.engine.anthy.shortcut" if engine == "anthy"
                else "org.freedesktop.ibus.engine.table" if table
                else "com.github.libpinyin.ibus-libpinyin." + engine)
        schema = source.lookup(name, True) if source else None
        if not schema:
            raise ValueError("esquema nativo no disponible: " + name)
        path = "/org/freedesktop/ibus/engine/table/" + engine.removeprefix("table:") + "/" if table else None
        settings = Gio.Settings.new_full(schema, None, path)
        changes = {}
        required = (("default", "atok", "wnn") if engine == "anthy" else
                    ("keybindings", "inputmode") if table else ("main-switch", "init-chinese"))
        if not all(schema.has_key(key) for key in required):
            raise ValueError("esquema de atajos incompatible")
        if engine == "anthy":
            for key in required:
                original = settings.get_value(key)
                if original.get_type_string() != "a{sv}":
                    raise ValueError("formato desconocido de atajos de Anthy")
                bindings = original.unpack()
                if not all(isinstance(v, list) and all(isinstance(x, str) for x in v)
                           for v in bindings.values()):
                    raise ValueError("formato desconocido de atajos de Anthy")
                updated = _without_anthy_toggles(bindings)
                if updated != bindings:
                    changes[key] = GLib.Variant("a{sv}", {
                        k: GLib.Variant("as", v) for k, v in updated.items()})
        elif table:
            # Table defaults vary by dictionary. Preserve only actual user
            # overrides rather than freezing every generic schema default.
            original = settings.get_user_value("keybindings")
            bindings = original.unpack() if original is not None else {}
            if not all(isinstance(v, list) and all(isinstance(x, str) for x in v)
                       for v in bindings.values()):
                raise ValueError("formato desconocido de atajos de tabla")
            bindings["toggle_input_mode_on_off"] = []
            changes = {"keybindings": GLib.Variant("a{sv}", {
                           k: GLib.Variant("as", v) for k, v in bindings.items()}),
                       "inputmode": GLib.Variant("i", 1)}
        else:
            # Empty accelerator matches no input; initialize in Chinese.
            changes = {"main-switch": GLib.Variant("s", ""),
                       "init-chinese": GLib.Variant("b", True)}
        changes = {key: value for key, value in changes.items()
                   if not settings.get_value(key).equal(value)}
        if not all(settings.is_writable(key) for key in changes):
            raise ValueError("preferencias nativas no modificables")
        settings.delay()
        for key, value in changes.items():
            if not settings.set_value(key, value):
                settings.revert()
                raise ValueError("no se pudo desasignar " + key)
        settings.apply()
        Gio.Settings.sync()
        if any(not settings.get_value(key).equal(value) for key, value in changes.items()):
            raise ValueError("IBus no confirmó las preferencias")
    except (ImportError, ValueError, TypeError, RuntimeError) as exc:
        # Don't activate a known engine with competing toggles when policy
        # could not be applied. No global bindings are touched.
        raise IMEError("No se pudieron desactivar los atajos internos de " + engine + ": " + str(exc)) from exc
    return "Atajos internos de activación desasignados."


def _verify_installation(engine):
    if isinstance(engine, str) and engine.startswith("m17n:t:uok-"):
        from . import composition as c, composition_native as native
        ident = engine.removeprefix("m17n:t:uok-")
        try:
            native.validate_activation(ident)
        except (c.CompositionError, OSError) as exc:
            raise IMEError(str(exc)) from exc
    from . import ime_packages
    ime_packages.require_installed_engine(engine)
    if engine not in {e.id for e in installed_engines()}:
        raise IMEError("El motor no está anunciado actualmente por IBus.")


def activate(engine):
    before, current = _ready(engine)
    _verify_installation(engine)
    native_detail = configure_native_shortcuts(engine)
    target = ("ibus", engine)
    if current[0] == "xkb":
        _remember_normal(current)
    base = current if current[0] == "xkb" else _last_normal(before)
    if current[0] == "ibus":
        actual = ("xkb", bridge.ime_layout())
        if actual in before:
            base = actual
    if not base:
        raise IMEError("No hay distribución XKB normal que conservar.")
    added = target not in before
    if added:
        add(engine)
    try:
        result = bridge.activate_ime(engine, base[1])
        if not result.ok:
            raise IMEError(result.message + (": " + result.details if result.details else ""))
        for attempt in range(12):
            observed = current_engine()
            if observed == engine:
                _remember_engine(engine)
                detail = ensure_composition(engine)
                return ActivationResult.ok_result("Motor IBus confirmado: " + engine
                                                 + ". " + (detail or "Comprueba su modo de escritura.")
                                                 + " " + native_detail)
            if attempt < 11:
                time.sleep(.2)
        raise IMEError("GNOME seleccionó " + engine + ", pero IBus informa: "
                       + (observed or "motor no verificable") + ".")
    except (IMEError, PublicationError, OSError) as exc:
        # Never leave a newly registered, failed engine in GNOME if we can
        # safely restore the exact previous selection and list.
        if added and system.strict_gnome_sources() == before + [target]:
            selected = bridge.current_source()
            try:
                if selected == target:
                    restored = (bridge.activate_source(*current) if current[0] == "xkb"
                                else bridge.activate_ime(current[1], base[1]))
                    if not restored.ok:
                        raise IMEError(restored.message)
                if bridge.current_source() == current:
                    remove(engine)
            except (IMEError, PublicationError, OSError) as rollback:
                raise IMEError(f"{exc} No se pudo revertir la fuente añadida: {rollback}") from exc
        raise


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
        _verify_installation(engine)
        if target in before:
            if bridge.has_input_source(*target) is not True:
                raise IMEError("El motor está configurado, pero GNOME no confirma que esté disponible.")
            return ActivationResult.ok_result("El motor ya está añadido.")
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
