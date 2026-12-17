import json
import os
import tempfile
import re
import unicodedata
from pathlib import Path

HOME = Path.home()
CONFIG = HOME / ".config" / "teclado-indicador"
PROFILES = CONFIG / "profiles"
XKB_DIR = CONFIG / "xkb"
USER_XKB = HOME / ".xkb" / "symbols"
CURRENT_PROFILE = CONFIG / "current-profile.json"


def ensure_dirs():
    for directory in (CONFIG, PROFILES, XKB_DIR, USER_XKB):
        directory.mkdir(parents=True, exist_ok=True)


def safe_id(name):
    name = unicodedata.normalize("NFKD", str(name or ""))
    name = name.encode("ascii", "ignore").decode("ascii")
    name = name.lower()
    name = re.sub(r"[^a-z0-9]+", "_", name)
    name = name.strip("_")
    return name or "configuracion"


def load_profiles(profiles_dir=PROFILES):
    profiles = []
    for file in sorted(Path(profiles_dir).expanduser().glob("*.json")):
        try:
            profile = json.loads(file.read_text(encoding="utf-8"))
            profile["_profile_file"] = str(file)
            profiles.append(profile)
        except Exception:
            pass
    return profiles


def find_profile(name_or_id, profiles_dir=PROFILES):
    for profile in load_profiles(profiles_dir):
        if profile.get("id") == name_or_id or profile.get("name") == name_or_id:
            return profile
    return None


def _name_identity(name):
    return " ".join(unicodedata.normalize("NFKC", str(name or "")).casefold().split())


def keymap_identity(text):
    """Compare resolved XKB semantics, ignoring only section/group labels."""
    text = re.sub(r'(?m)^(\s*xkb_(?:keycodes|types|compatibility|symbols|geometry))\s+"[^"]*"',
                  r"\1", text)
    text = re.sub(r'(?mi)^\s*name\s*\[\s*group\d+\s*\]\s*=\s*"(?:[^"\\]|\\.)*"\s*;\s*$', "", text)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def validate_new_configuration(name, xkb_file, profiles, native_sources, shortcut_data, *, exclude_id=None):
    """Require a unique name AND a new map/shortcut combination.

    Only configured system sources and saved UOK profiles count, not the
    entire installed XKB catalogue. Compare compiled maps rather than
    wrappers, comments or names inside a symbols file.
    """
    from . import layout_preview, bindings, references, profile_inventory, user_xkb
    from .source_utils import source_id_to_include
    import subprocess
    profiles = list(profiles)
    identity = _name_identity(name)
    if not identity:
        raise ValueError("Introduce un nombre distinto para la nueva configuración.")
    empty = {"version": 2, "reference": "original", "rules": {}}
    now = bindings.decode(shortcut_data or empty)
    native_sources = list(native_sources)
    labels = {(item[0], item[1]): item[2] for item in native_sources if len(item) > 2}
    native, _ = profile_inventory.grouped_sources(
        [(item[0], item[1]) for item in native_sources if len(item) >= 2], profiles)
    profiles = [profile for profile in profiles if profile.get("id") != exclude_id]
    for profile in profiles:
        if identity in {_name_identity(profile.get("name")), _name_identity(profile.get("id"))}:
            raise ValueError("Ya existe un perfil UOK con ese nombre. Elige otro nombre.")
    catalogue = references.catalogue()
    for _, kind, sid in native:
        label = catalogue.get(sid, (sid, "", ""))[0]
        if identity in {_name_identity(sid), _name_identity(label),
                        _name_identity(labels.get((kind, sid)))}:
            raise ValueError("Ese nombre pertenece a una fuente añadida al sistema. Elige otro nombre.")
    candidate = keymap_identity(layout_preview.compile_layout("uok_preview", original=xkb_file))
    for profile in profiles:
        if not profile.get("xkb_file"):
            continue
        try:
            old = bindings.load(profile)
            if old != now:
                continue
            existing = keymap_identity(layout_preview.compile_profile(profile))
        except (OSError, ValueError, KeyError, user_xkb.PublicationError, subprocess.TimeoutExpired):
            continue  # Broken/experimental profiles cannot prove equivalence.
        if existing == candidate:
            raise ValueError("Ya existe una configuración con la misma distribución y los mismos atajos: " +
                             profile.get("name", profile["id"]) + " (" + profile["id"] + ").")
    if now == empty:
        for _, kind, sid in native:
            if kind != "xkb":
                continue
            try:
                existing = keymap_identity(layout_preview.compile_layout(source_id_to_include(sid)))
            except (OSError, ValueError, subprocess.TimeoutExpired):
                continue
            if existing == candidate:
                raise ValueError("Ya existe una configuración con la misma distribución y los mismos atajos, "
                                 "añadida al sistema (" + sid + "). Cambia la distribución o sus atajos.")
    return


def unique_layout_id(base_id, profiles_dir=PROFILES, user_xkb_dir=USER_XKB):
    candidate = base_id
    counter = 2
    profiles_dir = Path(profiles_dir).expanduser()
    user_xkb_dir = Path(user_xkb_dir).expanduser()
    while True:
        profile_file = profiles_dir / f"{candidate}.json"
        xkb_file = user_xkb_dir / candidate
        if not (profile_file.exists() or profile_file.is_symlink() or
                xkb_file.exists() or xkb_file.is_symlink()):
            return candidate
        candidate = f"{base_id}_{counter}"
        counter += 1


def delete_file_if_safe(path_str, extra_allowed_dirs=()):
    if not path_str:
        return
    path = Path(path_str).expanduser().resolve()
    allowed_dirs = [USER_XKB.resolve(), XKB_DIR.resolve(), PROFILES.resolve()]
    allowed_dirs.extend(Path(p).expanduser().resolve() for p in extra_allowed_dirs)
    allowed = any(str(path).startswith(str(directory) + "/") or path == directory for directory in allowed_dirs)
    if allowed and path.exists() and path.is_file():
        path.unlink()


def _create_file(path, data):
    """Atomically create without replacing an existing file or symlink."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.link(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def create_published_profile(name, xkb_file, profiles_dir=PROFILES,
                             user_xkb_dir=USER_XKB, *, shortcuts=None, drafts=None):
    """Save and publish a new profile, never change the active keyboard.

    Publication validates both the staged and installed map. On a normal
    failure remove only files created by this invocation, not existing
    profiles or publications. A process crash may leave a local profile,
    which can be recovered using the explicit publication command.
    """
    from . import user_xkb
    profiles_dir, user_xkb_dir = Path(profiles_dir), Path(user_xkb_dir)
    for directory in (profiles_dir, user_xkb_dir):
        if (directory.resolve() != directory or not directory.is_dir() or
                directory.stat().st_uid != os.getuid()):
            raise user_xkb.PublicationError("Refusing redirected or missing profile directories")
    layout_id = unique_layout_id(safe_id(name), profiles_dir, user_xkb_dir)
    dest = user_xkb_dir / layout_id
    metadata = profiles_dir / (layout_id + ".json")
    profile = {"type": "imported-profile", "id": layout_id, "name": name, "xkb_file": str(dest)}
    if shortcuts:
        from . import ime_shortcuts
        ime_shortcuts.assert_no_ime_collision(shortcuts)
        profile["shortcuts"] = shortcuts
    if drafts:
        profile["shortcut_drafts"] = drafts
    # Fail before touching local files if the identifier is not available.
    if user_xkb.publication_exists(profile):
        raise user_xkb.PublicationError("Existing publication for this ID; choose another name")
    payload = Path(xkb_file).read_bytes()
    record = (json.dumps(profile, indent=2, ensure_ascii=False) + "\n").encode()
    created = []
    publishing = False
    try:
        for path, data in ((dest, payload), (metadata, record)):
            _create_file(path, data)
            created.append((path, data))
        publishing = True
        sid = user_xkb.publish(profile, new=True)
    except Exception as exc:
        # If rollback itself failed, keep the metadata needed to recover an
        # incomplete publication instead of creating an orphan.
        if publishing:
            try:
                remains = user_xkb.publication_exists(profile)
            except (OSError, user_xkb.PublicationError):
                remains = True
            if remains:
                raise user_xkb.PublicationError(
                    f"{exc}; perfil local conservado porque no se pudo descartar una publicación") from exc
        for path, data in reversed(created):
            if user_xkb.read_file(path) == data:
                path.unlink()
        raise
    return profile, sid
