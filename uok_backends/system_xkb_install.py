import ast
import json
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
CONFIG = Path.home() / ".config" / "teclado-indicador"
PROFILES = CONFIG / "profiles"
CURRENT_PROFILE = CONFIG / "current-profile.json"


def run(cmd, **kwargs):
    return subprocess.run([str(x) for x in cmd], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, **kwargs)


def profile_system_xkb_id(profile):
    """Return the technical GNOME/XKB layout id for a UOK profile.

    Use the profile id itself as the system layout id. This mirrors the case
    that worked in testing (uok_test_wayland): GNOME's technical source and
    the UOK profile have the same id, while UOK hides the technical source from
    its own UI. Older patches prefixed non-uok profiles as uok_<id>; those
    sources are still cleaned up/hidden, but new and reactivated profiles use
    the profile id directly.
    """
    profile_id = (profile or {}).get("id") or (profile or {}).get("name") or "profile"
    return safe_id(str(profile_id))


def legacy_profile_system_xkb_ids(profile):
    ids = []
    existing = (profile or {}).get("system_xkb_id")
    if existing:
        ids.append(str(existing))
    try:
        canonical = profile_system_xkb_id(profile)
    except Exception:
        canonical = None
    if canonical:
        ids.append(canonical)
        if not canonical.startswith("uok_"):
            ids.append("uok_" + canonical)
    out = []
    seen = set()
    for value in ids:
        if value and value not in seen:
            seen.add(value)
            out.append(value)
    return out


def _profile_file(profile):
    path = (profile or {}).get("_profile_file")
    if path:
        return Path(path).expanduser()
    profile_id = (profile or {}).get("id")
    if profile_id:
        return PROFILES / f"{profile_id}.json"
    return None


def update_profile_wayland_metadata(profile, system_id):
    profile = dict(profile or {})
    profile["system_xkb_id"] = system_id
    profile["wayland_ready"] = True
    path = _profile_file(profile)
    if path is not None:
        try:
            data = dict(profile)
            data.pop("_profile_file", None)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
    return profile


def system_layout_file(system_id):
    return SYSTEM_SYMBOLS_DIR / system_id


def is_system_layout_installed(system_id):
    if not system_layout_file(system_id).exists():
        return False
    try:
        text = EVDEV_XML.read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return False
    return f"<name>{system_id}</name>" in text


def system_layout_matches_profile(profile, system_id):
    """Return True only when the installed symbols file matches the profile file.

    GNOME Wayland uses /usr/share/X11/xkb/symbols/<system_id>, not the
    profile copy in ~/.xkb. If the user edits/recreates a profile with the same
    ID, the system file can be stale even though Show full configuration reads
    the new profile file correctly. In that case activating the hidden GNOME
    source applies the old layout.
    """
    try:
        src = Path((profile or {}).get("xkb_file", "")).expanduser()
        dst = system_layout_file(system_id)
        if not src.exists() or not dst.exists():
            return False
        return src.read_bytes() == dst.read_bytes()
    except Exception:
        return False


def _literal_gsettings_sources(raw):
    try:
        value = ast.literal_eval((raw or "").strip())
    except Exception:
        return []
    out = []
    if not isinstance(value, (list, tuple)):
        return out
    for item in value:
        try:
            source_type, source_id = item[0], item[1]
        except Exception:
            continue
        if source_type and source_id:
            out.append((str(source_type), str(source_id)))
    return out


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

    # Some GNOME builds only allow Eval while unsafe_mode is enabled. Try to
    # enable it just for this activation and restore the previous value. If
    # the shell rejects Eval entirely, this still fails harmlessly and callers
    # can fall back to gsettings/log-out.
    expr_unsafe = (
        "(() => { "
        "const old = global.context.unsafe_mode; "
        "global.context.unsafe_mode = true; "
        "try { "
        "const mgr = imports.ui.status.keyboard.getInputSourceManager(); "
        "const values = Object.values(mgr.inputSources || {}); "
        f"const src = values.find(s => s && s.type === {st} && s.id === {sid}); "
        "if (!src) return 'not-found:' + values.map(s => s.type + ':' + s.id).join(','); "
        "src.activate(); return 'activated'; "
        "} finally { global.context.unsafe_mode = old; } "
        "})()"
    )
    return _gnome_shell_eval(expr_unsafe)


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


def _has_uok_marker(text, system_id):
    start = f"<!-- UOK layout: {system_id} -->"
    end = f"<!-- /UOK layout: {system_id} -->"
    blocks = re.findall(re.escape(start) + r"(.*?)" + re.escape(end), text, re.S)
    return len(blocks) == 1 and f"<name>{system_id}</name>" in blocks[0]


def _existing_managed_layout(profile, system_id):
    """Reuse only an already registered, matching legacy layout, without edits."""
    try:
        if not re.fullmatch(r"[a-z0-9_]+", system_id):
            return False
        path = system_layout_file(system_id)
        if path.is_symlink() or not path.is_file():
            return False
        text = EVDEV_XML.read_text(encoding="utf-8")
        if not _has_uok_marker(text, system_id):
            return False
        # Reject ambiguous registry IDs and never adopt a native layout.
        if text.count(f"<name>{system_id}</name>") != 1:
            return False
        return system_layout_matches_profile(profile, system_id)
    except (OSError, UnicodeError):
        return False


def install_profile_as_system_layout(profile):
    if not profile:
        return ActivationResult.fail("Perfil vacío.")
    system_id = profile_system_xkb_id(profile)
    if _existing_managed_layout(profile, system_id):
        update_profile_wayland_metadata(profile, system_id)
        return ActivationResult.ok_result(system_id)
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



def remove_gnome_source(source_id):
    sources = strict_gnome_sources()
    if sources is None:
        return ActivationResult.fail("No se pudo consultar la lista de fuentes GNOME.")
    target = ("xkb", source_id)
    if target not in sources:
        return ActivationResult.ok_result("Fuente GNOME no estaba añadida.")
    current_index = 0
    try:
        cur = run(["gsettings", "get", GNOME_SCHEMA, "current"])
        m = re.search(r"(\d+)", cur.stdout or "")
        if m:
            current_index = int(m.group(1))
    except Exception:
        current_index = 0
    removed_index = sources.index(target)
    new_sources = [item for item in sources if item != target]
    result = run(["gsettings", "set", GNOME_SCHEMA, GNOME_KEY, _sources_literal(new_sources)])
    if result.returncode != 0:
        return ActivationResult.fail("No se pudo quitar la fuente de GNOME.", result.stderr or result.stdout)
    if new_sources:
        new_current = min(current_index, len(new_sources) - 1)
        if removed_index <= current_index:
            new_current = max(0, current_index - 1)
        run(["gsettings", "set", GNOME_SCHEMA, "current", str(new_current)])
    return ActivationResult.ok_result("Fuente GNOME eliminada.")


def remove_system_layout(system_id):
    return remove_system_layouts([system_id])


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
    ids = legacy_profile_system_xkb_ids(profile)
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
            "Existe una referencia GNOME heredada; requiere migración segura.",
        )
    return ActivationResult.ok_result("No hay referencias GNOME/XKB asociadas.")
