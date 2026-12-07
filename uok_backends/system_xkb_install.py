import ast
import os
import re
import shlex
import subprocess
from pathlib import Path

from .result import ActivationResult
from .profile_store import safe_id

GNOME_SCHEMA = "org.gnome.desktop.input-sources"
GNOME_KEY = "sources"
SYSTEM_SYMBOLS_DIR = Path("/usr/share/X11/xkb/symbols")
EVDEV_XML = Path("/usr/share/X11/xkb/rules/evdev.xml")


def run(cmd, **kwargs):
    return subprocess.run([str(x) for x in cmd], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, **kwargs)


def profile_system_xkb_id(profile):
    """Return one technical identifier, without guessing historical aliases."""
    profile_id = (profile or {}).get("id") or (profile or {}).get("name") or "profile"
    return safe_id(str(profile_id))


def profile_system_xkb_ids(profile):
    """Exact identifiers only: the current ID and any explicitly recorded ID."""
    if not profile:
        return []
    return sorted({str(value) for value in
                   (profile.get("id"), profile.get("system_xkb_id")) if value})


def system_layout_file(system_id):
    return SYSTEM_SYMBOLS_DIR / system_id


def strict_gnome_sources():
    try:
        result = run(["gsettings", "get", GNOME_SCHEMA, GNOME_KEY])
        if result.returncode != 0:
            return None
        raw = (result.stdout or "").strip()
        if raw.startswith("@a(ss) "):
            raw = raw[len("@a(ss) "):]
        value = ast.literal_eval(raw)
        if not isinstance(value, list) or any(
            not isinstance(item, tuple) or len(item) != 2
            or not all(isinstance(part, str) and part for part in item)
            for item in value
        ):
            return None
        return value
    except (OSError, ValueError, SyntaxError):
        return None


def gnome_sources():
    return strict_gnome_sources() or []


def _sources_literal(sources):
    return "[" + ", ".join(f"({source_type!r}, {source_id!r})" for source_type, source_id in sources) + "]"


def ensure_gnome_source(source_id):
    sources = strict_gnome_sources()
    if sources is None:
        return ActivationResult.fail("No se pudo consultar la lista de fuentes GNOME.")
    target = ("xkb", source_id)
    if target not in sources:
        sources.append(target)
        value = _sources_literal(sources)
        result = run(["gsettings", "set", GNOME_SCHEMA, GNOME_KEY, value])
        if result.returncode != 0:
            return ActivationResult.fail("No se pudo añadir la fuente a GNOME.", result.stderr or result.stdout)
    return ActivationResult.ok_result("Fuente GNOME disponible.")


def _set_gsettings_current(index):
    return run(["gsettings", "set", GNOME_SCHEMA, "current", str(index)])


def _set_gsettings_mru_first(source_id):
    sources = strict_gnome_sources()
    if sources is None:
        return subprocess.CompletedProcess([], 1, "", "No se pudo consultar GNOME.")
    target = ("xkb", source_id)
    ordered = [target] + [item for item in sources if item != target]
    return run(["gsettings", "set", GNOME_SCHEMA, "mru-sources", _sources_literal(ordered)])


def _gnome_shell_eval(expr):
    return run([
        "gdbus", "call", "--session",
        "--dest", "org.gnome.Shell",
        "--object-path", "/org/gnome/Shell",
        "--method", "org.gnome.Shell.Eval",
        expr,
    ])


def _gnome_shell_activate_source(source_type, source_id):
    # In GNOME, changing org.gnome.desktop.input-sources current with
    # gsettings may update dconf without asking GNOME Shell/Mutter to switch
    # the actual input source. Activate through the Shell manager when possible.
    #
    # Do not address inputSources only by numeric index: on several GNOME
    # versions it is an object/map, not a plain JS array, so inputSources[2]
    # can evaluate to undefined and org.gnome.Shell.Eval just returns
    # (false, ''). Find the source by type+id instead.
    import json as _json
    st = _json.dumps(str(source_type))
    sid = _json.dumps(str(source_id))
    expr = (
        "(() => { "
        "const mgr = imports.ui.status.keyboard.getInputSourceManager(); "
        "const values = Object.values(mgr.inputSources || {}); "
        f"const src = values.find(s => s && s.type === {st} && s.id === {sid}); "
        "if (!src) return 'not-found:' + values.map(s => s.type + ':' + s.id).join(','); "
        "src.activate(); "
        "return 'activated'; "
        "})()"
    )
    result = _gnome_shell_eval(expr)
    if result.returncode == 0 and "activated" in (result.stdout or ""):
        return result

    return result


def _sync_xwayland_best_effort(source_id):
    # The GNOME Wayland compositor uses gsettings/input-sources, but Xwayland
    # clients can still keep the old XKB map. The UOK indicator already syncs
    # those clients when activating a GNOME system source; do the same from the
    # CLI and from UOK profile activation so a profile behaves like its hidden
    # system-source implementation. This is best-effort and never decides
    # success/failure of the GNOME activation.
    layout = (source_id or "").split("+", 1)[0].split(":", 1)[0]
    if not layout:
        return
    env = os.environ.copy()
    for cmd in (["setxkbmap", layout], ["bash", "-lc", "sleep 0.35; setxkbmap " + shlex.quote(layout)]):
        try:
            if cmd[0] == "bash":
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, start_new_session=True)
            else:
                run(cmd, env=env)
        except Exception:
            pass

def activate_gnome_source_id(source_id):
    sources = gnome_sources()
    try:
        index = sources.index(("xkb", source_id))
    except ValueError:
        return ActivationResult.fail("La fuente XKB no está añadida en GNOME.", source_id)

    # Keep MRU/current coherent first; GNOME uses MRU when cycling sources and
    # current lets UOK/current reflect the intended state even if Shell needs a
    # logout to load a newly registered layout.
    mru = _set_gsettings_mru_first(source_id)
    if mru.returncode != 0:
        return ActivationResult.fail("No se pudo actualizar MRU de GNOME.", mru.stderr)
    current = _set_gsettings_current(index)
    shell = _gnome_shell_activate_source("xkb", source_id)
    _sync_xwayland_best_effort(source_id)

    shell_text = ((shell.stdout or "") + (shell.stderr or "")).strip()
    if shell.returncode == 0 and "activated" in shell_text:
        return ActivationResult.ok_result("Fuente GNOME activada.")
    if current.returncode != 0:
        details = (shell_text or current.stderr or current.stdout or "").strip()
        return ActivationResult.fail("No se pudo activar la fuente GNOME.", details)

    # gsettings succeeded but Shell did not confirm actual activation. This is
    # common right after adding a new XKB layout to evdev.xml in the same
    # Wayland session. Tell callers the intended state is set, but the user may
    # need to log out once.
    details = shell_text or "GNOME Shell no confirmó la activación; puede requerir cerrar sesión tras instalar un layout nuevo."
    return ActivationResult.ok_result("Fuente GNOME marcada como actual; puede requerir cerrar sesión.", details)


def _xml_escape(text):
    return (str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;"))


# System XKB belongs to the distribution. Do not write to it, even when
# /usr/share/X11/xkb is a symlink to a new package-managed root.
# A separately validated external registration backend is required.
SYSTEM_XKB_WRITE_BLOCKED = (
    "Las modificaciones globales de XKB están deshabilitadas mientras se "
    "valida un backend seguro. Se conserva el perfil local."
)


def system_xkb_root():
    try:
        return SYSTEM_SYMBOLS_DIR.parent.resolve()
    except (OSError, RuntimeError):
        return "unknown (unable to resolve XKB root)"


def install_profile_as_system_layout(profile):
    if not profile:
        return ActivationResult.fail("Perfil vacío.")
    system_id = profile_system_xkb_id(profile)
    return ActivationResult.fail(
        SYSTEM_XKB_WRITE_BLOCKED,
        f"Layout: {system_id}; raíz XKB: {system_xkb_root()}",
    )


def ensure_profile_available_in_gnome(profile):
    install = install_profile_as_system_layout(profile)
    if not install.ok:
        return install
    system_id = install.message
    added = ensure_gnome_source(system_id)
    if not added.ok:
        return added
    return ActivationResult.ok_result(system_id)


def activate_profile_gnome_wayland(profile):
    available = ensure_profile_available_in_gnome(profile)
    if not available.ok:
        return available
    system_id = available.message
    activated = activate_gnome_source_id(system_id)
    if not activated.ok:
        return activated
    return ActivationResult.ok_result(system_id)



def remove_system_layouts(system_ids):
    """Read-only preflight: refuse removal while any global resource exists."""
    ids = {str(value).strip() for value in (system_ids or []) if value}
    if not ids:
        return ActivationResult.ok_result("Sin layout de sistema.")
    if any(not re.fullmatch(r"[A-Za-z0-9_.-]+", value) or value in {".", ".."} for value in ids):
        return ActivationResult.fail("Identificador XKB inválido.")
    try:
        text = EVDEV_XML.read_text(encoding="utf-8")
        plain_path = EVDEV_XML.with_name("evdev")
        plain = plain_path.read_text(encoding="utf-8") if plain_path.exists() else ""
        if not SYSTEM_SYMBOLS_DIR.is_dir():
            raise OSError("No se puede consultar el directorio de símbolos XKB")
        for system_id in sorted(ids):
            path = system_layout_file(system_id)
            if (path.exists() or path.is_symlink()
                or f"<name>{system_id}</name>" in text
                or f"<!-- UOK layout: {system_id} -->" in text
                or re.search(r"^\s*" + re.escape(system_id) + r"\s*=\s*" + re.escape(system_id) + r"\s*$", plain, re.M)):
                return ActivationResult.fail(SYSTEM_XKB_WRITE_BLOCKED, f"Recurso global: {system_id}")
    except (OSError, UnicodeError) as exc:
        return ActivationResult.fail("No se pudo verificar el registro XKB.", str(exc))
    return ActivationResult.ok_result("No hay recursos globales asociados.")


def remove_profile_system_layout(profile):
    ids = profile_system_xkb_ids(profile)
    if not ids:
        return ActivationResult.ok_result("Sin layout de sistema.")
    result = remove_system_layouts(ids)
    if not result.ok:
        return result
    sources = strict_gnome_sources()
    if sources is None:
        return ActivationResult.fail("No se pudo consultar la lista de fuentes GNOME.")
    if any(("xkb", system_id) in sources for system_id in ids):
        return ActivationResult.fail(
            SYSTEM_XKB_WRITE_BLOCKED,
            "Existe una referencia GNOME; se conserva el perfil para no dejar referencias rotas.",
        )
    return ActivationResult.ok_result("No hay referencias GNOME/XKB asociadas.")
