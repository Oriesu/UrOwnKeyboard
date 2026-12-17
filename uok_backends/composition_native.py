"""Publish declarative UOK dictionaries through the existing m17n input engine."""
import hashlib
import fcntl
from functools import wraps
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from . import composition as c, ime
from .user_xkb import atomic_write, read_file, PublicationError
from .result import ActivationResult


def native_name(ident):
    if not c._ID.fullmatch(ident):
        raise c.CompositionError("ID de diccionario no válido.")
    return "uok-" + ident


def engine_id(ident):
    return "m17n:t:" + native_name(ident)


def _quote(value):
    # m17n strings accept escaped double quotes and backslashes; no raw controls.
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"') + '"'


def compile_mim(dictionary):
    dictionary = c.parse(dictionary.as_dict())
    grouped = {}
    for rule in dictionary.rules:
        grouped.setdefault(rule.code, []).append(rule)
    lines = [";; UrOwnKeyboard composition v1", f"(input-method t {native_name(dictionary.id)})",
             f"(description {_quote(dictionary.name)})", f"(title {_quote(dictionary.name)})", "(map", " (uok-rules"]
    for code, rules in sorted(grouped.items()):
        ordered = sorted(rules, key=lambda rule: -rule.priority)
        groups = ["(" + " ".join(_quote(r.output) for r in ordered[i:i+9]) + ")" for i in range(0, len(ordered), 9)]
        # An explicit space finishes the spelling; prefixes never steal longer codes.
        lines.append(f'  ({_quote(code + " ")} ({" ".join(groups)}))')
    lines += [" )", " (uok-next ((Down) (select @+) (show)))",
              " (uok-prev ((Up) (select @-) (show)))",
              " (uok-confirm ((Return) (hide) (commit)) (\" \" (hide) (commit)))",
              " (uok-cancel ((Escape) (hide) (delete @<)))", ")",
              "(state", " (init (uok-rules (show) (shift choose)))",
              " (choose (uok-next) (uok-prev) (uok-confirm (shift init))",
              "  (uok-cancel (shift init)) (nil (hide) (commit) (shift init)))", ")", ""]
    return "\n".join(lines).encode("utf-8")


def _root():
    home = Path.home().resolve()
    path = Path(os.environ.get("M17NDIR") or home / ".m17n.d")
    if not path.is_absolute() or not path.is_relative_to(home) or path.resolve() != path or path == home:
        raise c.CompositionError("M17NDIR debe ser un directorio de usuario sin enlaces simbólicos.")
    return path


def _entry(ident):
    name = native_name(ident)
    return f'(input-method t {name} "t-{name}.mim")'.encode()


def _block(ident, raw):
    digest = hashlib.sha256(raw).hexdigest()
    return f";; UOK {native_name(ident)} sha256:{digest}\n".encode() + _entry(ident) + b"\n"


def _paths(ident):
    root = _root()
    return root / ("t-" + native_name(ident) + ".mim"), root / "mdb.dir"


def _read(path):
    try:
        return read_file(path)
    except (OSError, PublicationError) as exc:
        raise c.CompositionError(str(exc)) from exc


def _owned(ident):
    path, registry = _paths(ident)
    raw, reg = _read(path), _read(registry)
    entry = _entry(ident)
    if raw is None:
        if reg and entry in reg:
            raise c.CompositionError("Registro m17n huérfano; no se modificará automáticamente.")
        return None, reg or b""
    if reg is None or reg.count(_block(ident, raw)) != 1 or reg.count(entry) != 1:
        raise c.CompositionError("El archivo o registro m17n existente no pertenece a UOK o fue modificado.")
    return raw, reg


def publication(ident):
    raw, _ = _owned(ident)
    return raw is not None


def _probe(ident, raw):
    # Load only our generated input method through the real native library in
    # a disposable user directory; no daemon, keyboard input or user settings.
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp)
        (path / ("t-" + native_name(ident) + ".mim")).write_bytes(raw)
        (path / "mdb.dir").write_bytes(_entry(ident) + b"\n")
        try:
            result = subprocess.run([sys.executable, "-m", "uok_backends.composition_probe", native_name(ident)],
                                env={**os.environ, "M17NDIR": tmp}, cwd=Path(__file__).resolve().parents[1],
                                capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError) as exc:
            raise c.CompositionError("No se pudo validar m17n: " + str(exc)) from exc
        if result.returncode:
            raise c.CompositionError("m17n no validó el método. Instala ibus-m17n/m17n-db. " + result.stderr.strip()[-600:])


def _session():
    if not ime.is_gnome_wayland():
        raise c.CompositionError("Publicación protegida disponible por ahora en GNOME Wayland.")
    sources = ime.system.strict_gnome_sources()
    current = ime.bridge.current_source()
    if sources is None or current not in sources:
        raise c.CompositionError("No se pudo verificar la sesión GNOME.")
    return sources, current


def _serialized(function):
    @wraps(function)
    def locked(ident):
        root = c.root()
        root.mkdir(parents=True, exist_ok=True)
        fd = os.open(root / ".native.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            return function(ident)
        finally:
            os.close(fd)
    return locked


@_serialized
def publish(ident):
    dictionary = c.get(ident)
    raw = compile_mim(dictionary)
    old, registry_before = _owned(ident)
    if old == raw:
        return ActivationResult.ok_result("Método ya publicado; actualiza el catálogo si aún no aparece.")
    sources, _ = _session()
    target = ("ibus", engine_id(ident))
    if target in sources:
        raise c.CompositionError("Retira primero el método de las fuentes antes de republicarlo.")
    if old is None and engine_id(ident) in {e.id for e in ime.installed_engines()}:
        raise c.CompositionError("IBus ya anuncia ese ID; no se sobrescribirá.")
    from . import ime_packages
    package = ime_packages.package_inventory().get("ibus-m17n")
    if not package or not package.installed:
        raise c.CompositionError("Instala ibus-m17n desde el catálogo antes de publicar.")
    _probe(ident, raw)
    path, registry = _paths(ident)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Preserve foreign records verbatim. If our prior block exists, replace only it.
    if old is None:
        # Refuse even a noncanonical foreign reference to this reserved name.
        if native_name(ident).encode() in registry_before:
            raise c.CompositionError("El registro existente contiene el mismo nombre.")
        new_registry = registry_before + (b"\n" if registry_before and not registry_before.endswith(b"\n") else b"") + _block(ident, raw)
    else:
        new_registry = registry_before.replace(_block(ident, old), _block(ident, raw), 1)
    if _owned(ident) != (old, registry_before):
        raise c.CompositionError("El registro m17n cambió durante la operación.")
    atomic_write(path, raw)
    try:
        atomic_write(registry, new_registry)
    except (OSError, PublicationError):
        if old is None:
            path.unlink()
        else:
            atomic_write(path, old)
        raise
    return ActivationResult.ok_result("Método publicado localmente. Selecciona Activar para recargar IBus si aún no aparece.")


@_serialized
def unpublish(ident):
    old, registry_before = _owned(ident)
    if old is None:
        raise c.CompositionError("El método no está publicado.")
    sources, current = _session()
    target = ("ibus", engine_id(ident))
    if current == target:
        raise c.CompositionError("Desactiva el método antes de retirarlo.")
    if target in sources:
        ime.remove(target[1])
    path, registry = _paths(ident)
    if _owned(ident) != (old, registry_before):
        raise c.CompositionError("El registro m17n cambió; no se borrará.")
    atomic_write(registry, registry_before.replace(_block(ident, old), b"", 1))
    try:
        path.unlink()
    except OSError:
        atomic_write(registry, registry_before)
        raise
    return ActivationResult.ok_result("Publicación retirada; se conserva el diccionario. La lista IBus puede requerir una nueva sesión.")


def validate_activation(ident, *, require_live=True):
    old, _ = _owned(ident)
    if old is None:
        raise c.CompositionError("Publica primero el método.")
    if old != compile_mim(c.get(ident)):
        raise c.CompositionError("Hay cambios locales sin publicar.")
    engine = engine_id(ident)
    if require_live and engine not in {e.id for e in ime.installed_engines()}:
        raise c.CompositionError("IBus aún no anuncia el método. Cierra sesión y vuelve a entrar.")
    return engine


def activate(ident, *, refresh=False):
    engine = validate_activation(ident, require_live=not refresh)
    if refresh:
        try:
            live = {e.id for e in ime.installed_engines()}
        except ime.IMEError:
            live = set()
        if engine not in live:
            ime.refresh_registry(lambda engines: any(e.id == engine for e in engines))
    return ime.activate(engine)
