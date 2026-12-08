"""Opt-in user XKB publication. Never writes package-managed XKB files."""
import fcntl
import hashlib
import os
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path

from . import ctrl_shortcuts


class PublicationError(RuntimeError):
    pass


def source_id(profile):
    value = profile.get("id", "")
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9_]{1,100}", value):
        raise PublicationError("Invalid profile ID")
    return "uok_" + value


PROBE_PROFILE_ID = "ctrl_probe"
PROBE_MARKER = "ctrl-v1"


def is_shortcut_probe(profile):
    marked = profile.get("shortcut_probe") == PROBE_MARKER
    reserved = profile.get("id") == PROBE_PROFILE_ID
    if marked != reserved:
        raise PublicationError("Reserved Ctrl probe ID or invalid probe metadata")
    return marked


def user_root():
    home = Path.home().resolve()
    configured = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    if not configured.is_absolute():
        configured = home / ".config"
    root = configured / "xkb"
    # Conservative initial policy: never follow redirects outside the home.
    if not root.is_relative_to(home) or root.resolve() != root:
        raise PublicationError("XKB config directory must be a non-symlink path inside HOME")
    return root


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_file(path):
    if path.is_symlink():
        raise PublicationError(f"Refusing symlink: {path}")
    if not path.exists():
        return None
    if not path.is_file():
        raise PublicationError(f"Not a regular file: {path}")
    return path.read_bytes()


def atomic_write(path, data):
    if path.is_symlink():
        raise PublicationError(f"Refusing symlink: {path}")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def registry_bytes(entries):
    root = ET.Element("xkbConfigRegistry", version="1.1")
    root.append(ET.Comment(" UrOwnKeyboard managed registry v1 "))
    layouts = ET.SubElement(root, "layoutList")
    for sid, (label, checksum) in sorted(entries.items()):
        layout = ET.SubElement(layouts, "layout")
        layout.append(ET.Comment(" sha256:" + checksum + " "))
        item = ET.SubElement(layout, "configItem")
        ET.SubElement(item, "name").text = sid
        ET.SubElement(item, "shortDescription").text = "uok"
        ET.SubElement(item, "description").text = label
    ET.indent(root, space="  ")
    return (b'<?xml version="1.0" encoding="UTF-8"?>\n'
            b'<!DOCTYPE xkbConfigRegistry SYSTEM "xkb.dtd">\n'
            + ET.tostring(root, encoding="utf-8") + b"\n")


def read_registry(path):
    raw = read_file(path)
    if raw is None:
        return {}, None
    try:
        root = ET.fromstring(raw, parser=ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)))
        entries = {}
        for layout in root.findall("./layoutList/layout"):
            sid = layout.findtext("configItem/name")
            label = layout.findtext("configItem/description")
            marker = next((child.text or "" for child in layout if child.tag is ET.Comment), "")
            match = re.fullmatch(r" sha256:([a-f0-9]{64}) ", marker)
            if not sid or not re.fullmatch(r"uok_[a-z0-9_]{1,100}", sid) or not label or not match or sid in entries:
                raise ValueError("invalid entry")
            entries[sid] = (label, match.group(1))
        if raw != registry_bytes(entries):
            raise ValueError("registry is not exactly UOK-generated")
        return entries, raw
    except (ET.ParseError, ValueError) as exc:
        raise PublicationError("Existing user evdev.xml is not exclusively managed by UOK; no changes made") from exc


@contextmanager
def locked_root(root):
    root = Path(root)
    if root.resolve() != root:
        raise PublicationError("Refusing redirected XKB root")
    for path in (root, root / "symbols", root / "rules"):
        if path.is_symlink():
            raise PublicationError(f"Refusing symlink: {path}")
        path.mkdir(parents=True, exist_ok=True)
        if path.stat().st_uid != os.getuid():
            raise PublicationError(f"Directory is not owned by current user: {path}")
    lock = root / ".uok.lock"
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def validate(root, sid, data):
    with tempfile.TemporaryDirectory(prefix="uok-xkb-") as directory:
        stage = Path(directory)
        (stage / "symbols").mkdir()
        (stage / "symbols" / sid).write_bytes(data)
        try:
            result = subprocess.run(
                ["xkbcli", "compile-keymap", "--include", str(stage),
                 "--include-defaults", "--rules", "evdev", "--layout", sid],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PublicationError(f"Cannot validate XKB with xkbcli: {exc}") from exc
        if result.returncode:
            raise PublicationError("XKB compilation failed: " + result.stderr.strip()[:2000])


def validate_live(sid):
    """Compile using the normal lookup paths, not the staging directory."""
    try:
        result = subprocess.run(
            ["xkbcli", "compile-keymap", "--rules", "evdev", "--layout", sid],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PublicationError(f"Cannot validate published XKB: {exc}") from exc
    if result.returncode:
        raise PublicationError("Published XKB compilation failed: " + result.stderr.strip()[:2000])


def _check_owned(entries, sid, target):
    current = read_file(target)
    if sid in entries:
        if current is None or digest(current) != entries[sid][1]:
            raise PublicationError(f"Published symbols changed or missing: {sid}")
    elif current is not None:
        raise PublicationError(f"Existing symbols file is not owned by UOK: {sid}")
    return current


def _restore(path, previous):
    if previous is None:
        path.unlink(missing_ok=True)
    else:
        atomic_write(path, previous)


def _probe_aux(root, create=False):
    types = root / "types"
    if types.is_symlink() or types.resolve() != types:
        raise PublicationError("Refusing redirected types directory")
    if create:
        types.mkdir(exist_ok=True)
    if types.exists() and (not types.is_dir() or types.stat().st_uid != os.getuid()):
        raise PublicationError("Invalid user XKB types directory")
    return {
        types / ctrl_shortcuts.TYPE_FILE: ctrl_shortcuts.types_text().encode("utf-8"),
        root / "rules/evdev.post": ctrl_shortcuts.rules_text().encode("utf-8"),
    }


def _verify_probe_aux(aux, registered):
    for path, expected in aux.items():
        current = read_file(path)
        if registered:
            if current != expected:
                raise PublicationError(f"Probe auxiliary file changed or missing: {path}")
        elif current is not None:
            raise PublicationError(f"Existing auxiliary file is not owned by this probe: {path}")


def _compile_probe(stage=None):
    """Check that the types actually load, both alone and in a mixed map."""
    for layout in (ctrl_shortcuts.PROBE_ID, "es," + ctrl_shortcuts.PROBE_ID + ",de"):
        cmd = ["xkbcli", "compile-keymap"]
        if stage is not None:
            cmd.extend(["--include", str(stage), "--include-defaults"])
        cmd.extend(["--rules", "evdev", "--layout", layout])
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PublicationError(f"Cannot compile Ctrl probe: {exc}") from exc
        if result.returncode:
            raise PublicationError("Ctrl probe compilation failed: " + result.stderr.strip()[:2000])
        if not re.search(r'type(?:\[[^\]]+\])?\s*=\s*"UOK_PROBE_CTRL_ALPHA"', result.stdout):
            raise PublicationError("Compiled map did not apply the Ctrl probe key type")


def _probe_data(profile):
    try:
        return ctrl_shortcuts.symbols_text(Path(profile["xkb_file"]).read_text(encoding="utf-8")).encode("utf-8")
    except (ValueError, KeyError) as exc:
        raise PublicationError(f"Invalid Ctrl probe source: {exc}") from exc


def _validate_probe_stage(data):
    with tempfile.TemporaryDirectory(prefix="uok-ctrl-") as directory:
        stage = Path(directory)
        for folder in ("symbols", "types", "rules"):
            (stage / folder).mkdir()
        (stage / "symbols" / ctrl_shortcuts.PROBE_ID).write_bytes(data)
        for path, content in _probe_aux(stage).items():
            path.write_bytes(content)
        _compile_probe(stage)


def _check_collisions(sid):
    for directory in (Path("/usr/share/X11/xkb/symbols"), Path("/etc/xkb/symbols"),
                      Path.home() / ".xkb/symbols"):
        path = directory / sid
        if path.exists() or path.is_symlink():
            raise PublicationError(f"Layout ID already exists outside the user registry: {path}")


def _publish_probe(profile):
    sid = source_id(profile)
    root = user_root()
    data = _probe_data(profile)
    label = str(profile.get("name") or profile["id"])
    if any(ord(ch) < 32 for ch in label):
        raise PublicationError("Invalid profile name for XML")
    _check_collisions(sid)
    _validate_probe_stage(data)
    with locked_root(root):
        registry = root / "rules/evdev.xml"
        target = root / "symbols" / sid
        entries, previous_xml = read_registry(registry)
        previous = _check_owned(entries, sid, target)
        aux = _probe_aux(root)
        registered = sid in entries
        _verify_probe_aux(aux, registered)
        if registered:
            if previous != data or entries[sid][0] != label:
                raise PublicationError("Probe already published; unpublish before changing it")
            _compile_probe()
            return sid
        _probe_aux(root, create=True)
        entries[sid] = (label, digest(data))
        written = []
        try:
            for path, content in [*aux.items(), (target, data), (registry, registry_bytes(entries))]:
                atomic_write(path, content)
                written.append((path, previous_xml if path == registry else None))
            _compile_probe()
        except Exception:
            for path, old in reversed(written):
                _restore(path, old)
            raise
    return sid


def publish(profile):
    if is_shortcut_probe(profile):
        return _publish_probe(profile)
    sid = source_id(profile)
    root = user_root()
    data = Path(profile["xkb_file"]).read_bytes()
    if not data:
        raise PublicationError("Empty XKB symbols file")
    label = str(profile.get("name") or profile["id"])
    if any(ord(ch) < 32 for ch in label):
        raise PublicationError("Invalid profile name for XML")
    # Reject known collisions even if a user overlay would shadow the file.
    for directory in (Path("/usr/share/X11/xkb/symbols"), Path("/etc/xkb/symbols"),
                      Path.home() / ".xkb/symbols"):
        path = directory / sid
        if path.exists() or path.is_symlink():
            raise PublicationError(f"Layout ID already exists outside the user registry: {path}")
    validate(root, sid, data)
    with locked_root(root):
        registry = root / "rules/evdev.xml"
        target = root / "symbols" / sid
        entries, previous_xml = read_registry(registry)
        previous = _check_owned(entries, sid, target)
        entries[sid] = (label, digest(data))
        new_xml = registry_bytes(entries)
        if previous == data and previous_xml == new_xml:
            validate_live(sid)
            return sid
        # Both files are individually atomic. On ordinary failure restore the pair.
        # After a process crash any mismatch is refused instead of guessed.
        atomic_write(target, data)
        xml_written = False
        try:
            atomic_write(registry, new_xml)
            xml_written = True
            validate_live(sid)
        except Exception:
            try:
                if xml_written:
                    _restore(registry, previous_xml)
            finally:
                _restore(target, previous)
            raise
    return sid


def published_source_id(profile):
    """Report only an owned, intact publication; never infer identity by prefix."""
    root = user_root()
    if (root / "rules").is_symlink() or (root / "symbols").is_symlink():
        raise PublicationError("Refusing redirected user XKB paths")
    sid = source_id(profile)
    entries, _ = read_registry(root / "rules/evdev.xml")
    if sid not in entries:
        return None
    _check_owned(entries, sid, root / "symbols" / sid)
    if is_shortcut_probe(profile):
        _verify_probe_aux(_probe_aux(root), True)
    return sid


def publication_exists(profile):
    root = user_root()
    sid = source_id(profile)
    target = root / "symbols" / sid
    if root.is_symlink() or target.parent.is_symlink() or (root / "rules").is_symlink():
        raise PublicationError("Refusing redirected user XKB paths")
    if target.exists() or target.is_symlink():
        return True
    if is_shortcut_probe(profile):
        # Only exact generated auxiliary contents are evidence of a partial
        # publication. A foreign evdev.post must not trap an unpublished profile.
        for path, expected in _probe_aux(root).items():
            if path.is_file() and not path.is_symlink() and read_file(path) == expected:
                return True
    # A missing symbols file must not allow deletion of a referenced profile.
    registry = root / "rules/evdev.xml"
    raw = read_file(registry)
    if raw is None:
        return False
    try:
        tree = ET.fromstring(raw)
        return any(item.text == sid for item in tree.findall("./layoutList/layout/configItem/name"))
    except ET.ParseError as exc:
        raise PublicationError("Cannot inspect user XKB registry") from exc


def unpublish(profile, configured_sources):
    probe = is_shortcut_probe(profile)
    sid = source_id(profile)
    if configured_sources is None:
        raise PublicationError("GNOME sources unknown; cannot safely unpublish")
    if any(kind == "xkb" and (value == sid or value.startswith(sid + "+")) for kind, value in configured_sources):
        raise PublicationError("Remove this source in GNOME Settings before unpublishing")
    root = user_root()
    with locked_root(root):
        registry = root / "rules/evdev.xml"
        target = root / "symbols" / sid
        entries, previous_xml = read_registry(registry)
        previous = _check_owned(entries, sid, target)
        aux = _probe_aux(root) if probe else {}
        if probe:
            _verify_probe_aux(aux, sid in entries)
        if sid not in entries:
            return sid
        del entries[sid]
        if probe:
            # Remove the owned registry entry and all auxiliary files together.
            # Ordinary failures restore all files already changed.
            changed = []
            try:
                if entries:
                    atomic_write(registry, registry_bytes(entries))
                else:
                    registry.unlink()
                changed.append((registry, previous_xml))
                for path, old in [(target, previous), *aux.items()]:
                    path.unlink()
                    changed.append((path, old))
            except Exception:
                for path, old in reversed(changed):
                    _restore(path, old)
                raise
            return sid
        if entries:
            atomic_write(registry, registry_bytes(entries))
        else:
            registry.unlink()
        try:
            target.unlink()
        except Exception:
            _restore(registry, previous_xml)
            raise
    return sid
