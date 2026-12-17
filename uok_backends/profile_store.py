import hashlib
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


def file_hash(path):
    path = Path(path).expanduser()
    hasher = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def same_file(a, b):
    if not a and not b:
        return True
    if not a or not b:
        return False
    a = Path(a).expanduser()
    b = Path(b).expanduser()
    if not a.exists() or not b.exists():
        return False
    return file_hash(a) == file_hash(b)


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


def find_duplicate(xkb_file, profiles_dir=PROFILES):
    for profile in load_profiles(profiles_dir):
        if same_file(xkb_file, profile.get("xkb_file")):
            return profile
    return None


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
