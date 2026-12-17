"""User XKB publication. Never writes package-managed XKB files."""
import fcntl
import hashlib
import os
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path

from . import ctrl_shortcuts, shortcut_layers, manual_shortcuts, keypad_types


class PublicationError(RuntimeError):
    pass


def source_id(profile):
    value = profile.get("id", "")
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9_]{1,100}", value):
        raise PublicationError("Invalid profile ID")
    return "uok_" + value


PROBE_PROFILE_ID = "ctrl_probe"
PROBE_MARKER = "ctrl-v1"


LAYER_PROFILE_ID = "layers_probe"
LAYER_MARKER = "layers-v1"
PROBE_MARKERS = {PROBE_PROFILE_ID: PROBE_MARKER, LAYER_PROFILE_ID: LAYER_MARKER}
CTRL_SID = ctrl_shortcuts.PROBE_ID
LAYER_SID = shortcut_layers.PROBE_ID


def is_shortcut_probe(profile):
    marker = profile.get("shortcut_probe")
    expected = PROBE_MARKERS.get(profile.get("id"))
    if marker != expected:
        raise PublicationError("Reserved shortcut probe ID or invalid probe metadata")
    return expected is not None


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
    for sid, (label, checksum, *types) in sorted(entries.items()):
        if types:
            checksum += " types:" + types[0]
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
            match = re.fullmatch(r" sha256:([a-f0-9]{64})(?: types:([a-f0-9]{64}))? ", marker)
            if not sid or not re.fullmatch(r"uok_[a-z0-9_]{1,100}", sid) or not label or not match or sid in entries:
                raise ValueError("invalid entry")
            entries[sid] = (label, match.group(1)) + ((match.group(2),) if match.group(2) else ())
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
        types = keypad_types.types_for(data)
        if types:
            (stage / "types").mkdir()
            (stage / "types" / sid).write_bytes(types)
            (stage / "rules").mkdir()
            (stage / "rules/evdev.post").write_bytes(manual_shortcuts.shared_rules([sid]))
        try:
            result = subprocess.run(
                ["xkbcli", "compile-keymap", "--include", str(stage),
                 "--include-defaults", "--rules", "evdev", "--layout", sid],
                stdout=subprocess.PIPE if types else subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise PublicationError(f"Cannot validate XKB with xkbcli: {exc}") from exc
        if result.returncode:
            raise PublicationError("XKB compilation failed: " + result.stderr.strip()[:2000])

        if types:
            _verify_keypad_types(data, result.stdout)
            _validate_keypad_groups(sid, data, result.stdout.encode(), stage=stage)


def _verify_keypad_types(data, resolved):
    try:
        keypad_types.verify_compiled(data, resolved)
    except ValueError as exc:
        raise PublicationError(str(exc)) from exc


def _validate_keypad_groups(sid, data, reference, *, stage=None):
    """Verify the source when GNOME places it behind other layouts."""
    includes = ["--include", str(stage), "--include-defaults"] if stage else []
    # The other layouts are ordinary XKB layouts with physical AltGr.
    for index in range(1, 4):
        layouts = ["es", "de", "fr"][:index] + [sid]
        try:
            result = subprocess.run(["xkbcli", "compile-keymap", *includes, "--rules", "evdev",
                                      "--layout", ",".join(layouts)],
                                    capture_output=True, timeout=30, check=True)
            keypad_types.verify_group(data, reference, result.stdout, index)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            raise PublicationError(f"No se pudo verificar el teclado numérico en el grupo {index + 1}: {exc}") from exc


def _validate_native_keypad(sid, data):
    if not keypad_types.types_for(data):
        return
    try:
        result = subprocess.run(["xkbcli", "compile-keymap", "--rules", "evdev", "--layout", sid],
                                capture_output=True, timeout=30, check=True)
        _verify_keypad_types(data, result.stdout)
        _validate_keypad_groups(sid, data, result.stdout)
    except (OSError, subprocess.SubprocessError) as exc:
        raise PublicationError(f"Cannot verify published keypad: {exc}") from exc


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


def _shared_rules(entries, *, legacy=False, primary_only=False):
    probes = _probe_rules(entries)
    shared = [sid for sid, entry in entries.items() if entry and len(entry) == 3]
    if not shared:
        return probes
    return (probes or b"") + manual_shortcuts.shared_rules(shared, legacy=legacy, primary_only=primary_only)


def _probe_rules(entries):
    """Exact canonical rules; preserve the existing one-probe representation."""
    ctrl = CTRL_SID in entries
    layers = LAYER_SID in entries
    if ctrl and layers:
        pairs = f"{CTRL_SID} = +{CTRL_SID}(basic)\n{LAYER_SID} = +{LAYER_SID}(basic)\n"
        return ("// UOK experimental shared shortcut rules\n! layout = types\n" + pairs +
                "".join(f"! layout[{i}] = types\n" + pairs for i in range(1, 5))).encode()
    if ctrl:
        return ctrl_shortcuts.rules_text().encode()
    if layers:
        return shortcut_layers.rules_text().encode()
    return None


def _type_path(root, sid, create=False):
    # Reuse directory ownership and symlink checks without changing existing files.
    _probe_aux(root, create=create)
    return root / "types" / sid


def _verify_shared(root, entries, *, skip=(), allow_missing_rules=False):
    rules = root / "rules/evdev.post"
    actual_rules = read_file(rules)
    if actual_rules not in (_shared_rules(entries), _shared_rules(entries, legacy=True),
                            _shared_rules(entries, primary_only=True)) and not (allow_missing_rules and actual_rules is None):
        raise PublicationError("User evdev.post differs from the exact UOK rules; no changes made")
    for sid, entry in entries.items():
        if len(entry) == 3 and sid not in skip:
            _check_owned(entries, sid, root / "symbols" / sid)
            actual = read_file(_type_path(root, sid))
            if actual is None or digest(actual) != entry[2]:
                raise PublicationError(f"Published shortcut types changed or missing: {sid}")
    for sid in (CTRL_SID, LAYER_SID):
        if sid not in entries:
            continue
        data = _check_owned(entries, sid, root / "symbols" / sid)
        actual = read_file(_type_path(root, sid))
        if sid == CTRL_SID:
            valid = actual == ctrl_shortcuts.types_text().encode()
        else:
            marker = re.match(rb"// UOK types sha256:([a-f0-9]{64})\n", data)
            valid = bool(marker and actual is not None and digest(actual).encode() == marker.group(1))
        if not valid:
            raise PublicationError(f"Published shortcut types changed or missing: {sid}")


def _prepare_layers(profile):
    try:
        options = profile["shortcut_options"]
        if not isinstance(options, dict) or set(options) != {"reference", "layers", "overrides"}:
            raise ValueError("Invalid shortcut options")
        files, tables = shortcut_layers.prepare_probe(
            Path(profile["xkb_file"]).read_text(encoding="utf-8"),
            options["reference"], options["layers"], options["overrides"])
        types = files["types/" + LAYER_SID].encode()
        symbols = ("// UOK types sha256:" + digest(types) + "\n" +
                   files["symbols/" + LAYER_SID]).encode()
        return symbols, types, tables
    except (ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        raise PublicationError(f"Invalid layer probe: {exc}") from exc


def _verify_live_probes(entries, tables=None):
    if CTRL_SID in entries:
        _compile_probe()
    if LAYER_SID in entries:
        layouts = [LAYER_SID, "es," + LAYER_SID + ",de"]
        if CTRL_SID in entries:
            layouts.append("es," + CTRL_SID + "," + LAYER_SID + ",de")
        try:
            for layout in layouts:
                data = shortcut_layers.compile_map(layout)
                if not re.search(rb'type(?:\[[^\]]+\])?\s*=\s*"UOK_LAYERS_', data):
                    raise PublicationError("Layer types not loaded in compiled map")
                if CTRL_SID in layout and b'UOK_PROBE_CTRL_ALPHA' not in data:
                    raise PublicationError("Ctrl probe types missing from combined map")
                if tables is not None:
                    with shortcut_layers.Keymap(data) as km:
                        shortcut_layers.verify(km, tables, group=layout.split(",").index(LAYER_SID))
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            raise PublicationError(f"Live shortcut compilation failed: {exc}") from exc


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
    if sid == LAYER_SID:
        data, types_data, tables = _prepare_layers(profile)
    else:
        data = _probe_data(profile)
        types_data = ctrl_shortcuts.types_text().encode()
        tables = None
        _validate_probe_stage(data)
    label = str(profile.get("name") or profile["id"])
    if any(ord(ch) < 32 for ch in label):
        raise PublicationError("Invalid profile name for XML")
    _check_collisions(sid)
    with locked_root(root):
        registry = root / "rules/evdev.xml"
        target = root / "symbols" / sid
        rules = root / "rules/evdev.post"
        entries, previous_xml = read_registry(registry)
        previous = _check_owned(entries, sid, target)
        _verify_shared(root, entries)
        type_path = _type_path(root, sid)
        old_type = read_file(type_path)
        registered = sid in entries
        if registered:
            if previous != data or entries[sid][0] != label or old_type != types_data:
                raise PublicationError("Probe already published; unpublish before changing it")
            _verify_live_probes(entries, tables)
            return sid
        if old_type is not None:
            raise PublicationError(f"Existing types file is not owned by this probe: {type_path}")
        _type_path(root, sid, create=True)
        old_rules = read_file(root / "rules/evdev.post")
        entries[sid] = (label, digest(data))
        written = []
        try:
            for path, content, old in [(type_path, types_data, None),
                                       (rules, _shared_rules(entries), old_rules),
                                       (target, data, None),
                                       (registry, registry_bytes(entries), previous_xml)]:
                atomic_write(path, content)
                written.append((path, old))
            _verify_live_probes(entries, tables)
        except Exception:
            for path, old in reversed(written):
                _restore(path, old)
            raise
    return sid

def publication_data(profile):
    data = Path(profile["xkb_file"]).read_bytes()
    if not data:
        raise PublicationError("Empty XKB symbols file")
    if "shortcuts" in profile and not profile.get("state_probe"):
        try:
            return manual_shortcuts.build_publication(
                data.decode("utf-8"), profile["shortcuts"], source_id(profile)).encode("utf-8")
        except (ValueError, KeyError, OSError, subprocess.TimeoutExpired) as exc:
            raise PublicationError(f"Cannot compile profile shortcuts: {exc}") from exc
    return data


def shortcut_token(profile):
    """Match the local configuration with its intact published plan."""
    sid = published_source_id(profile)
    if not sid or "shortcuts" not in profile or profile.get("state_probe"):
        return None
    try:
        data = read_file(user_root() / "symbols" / sid)
        plan = manual_shortcuts.read_publication_plan(data.decode("utf-8"))
        expected = manual_shortcuts.plan_token(
            Path(profile["xkb_file"]).read_bytes().decode("utf-8"), profile["shortcuts"], sid)
        if not plan or plan.get("source") != sid or plan.get("token") != expected:
            raise ValueError("Published shortcuts are out of date")
        return expected
    except (ValueError, AttributeError, OSError, KeyError) as exc:
        raise PublicationError(f"Cannot verify shortcut plan: {exc}") from exc


def _publish_shared(root, profile, entries, previous_xml, data, previous, label, types):
    sid = source_id(profile)
    _verify_shared(root, entries)
    path = _type_path(root, sid, create=True)
    old_types = read_file(path)
    if old_types is not None and len(entries.get(sid, ())) != 3:
        raise PublicationError("Existing types file is not owned by UOK")
    old_rules = read_file(root / "rules/evdev.post")
    entries[sid] = (label, digest(data)) + ((digest(types),) if types else ())
    changed = []
    try:
        for target, new, old in (
                (path, types, old_types),
                (root / "rules/evdev.post", _shared_rules(entries), old_rules),
                (root / "symbols" / sid, data, previous),
                (root / "rules/evdev.xml", registry_bytes(entries), previous_xml)):
            if new != old:
                _restore(target, new)
                changed.append((target, old))
        validate_live(sid)
        _validate_native_keypad(sid, data)
        if not types:
            _validate_live_keypad(profile, sid, data)
        if types and profile.get("shortcuts"):
            try:
                symbols = data.decode()
                manual_shortcuts.verify_map(symbols, profile["shortcuts"],
                    manual_shortcuts.read_publication_plan(symbols), sid=sid, live=True)
            except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                raise PublicationError(f"No se pudo validar el grupo compartido: {exc}") from exc
    except Exception:
        for target, old in reversed(changed):
            _restore(target, old)
        raise
    return sid


def _validate_live_keypad(profile, sid, data):
    shortcuts = profile.get("shortcuts")
    if not shortcuts or not any(
            entry["trigger"]["key"] in manual_shortcuts.KEYPAD_TRIGGERS
            for entry in shortcuts["bindings"]):
        return
    try:
        symbols = data.decode("utf-8")
        manual_shortcuts.verify_map(symbols, shortcuts,
            manual_shortcuts.read_publication_plan(symbols), sid=sid, live=True)
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        raise PublicationError(f"No se pudo validar el teclado numérico publicado: {exc}") from exc


def publication_type_data(profile, sid, data):
    if profile.get("shortcuts") and not profile.get("state_probe"):
        return manual_shortcuts.publication_types(profile["shortcuts"], sid, data.decode("utf-8"))
    return keypad_types.types_for(data)


def publish(profile, *, new=False):
    if is_shortcut_probe(profile):
        if new:
            raise PublicationError("Reserved experimental profile ID")
        return _publish_probe(profile)
    sid = source_id(profile)
    root = user_root()
    data = publication_data(profile)
    types = publication_type_data(profile, sid, data)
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
        if new and (previous is not None or sid in entries):
            raise PublicationError("Existing publication for this ID; nothing overwritten")
        if types or len(entries.get(sid, ())) == 3:
            return _publish_shared(root, profile, entries, previous_xml, data, previous, label, types)
        entries[sid] = (label, digest(data))
        new_xml = registry_bytes(entries)
        if previous == data and previous_xml == new_xml:
            validate_live(sid)
            _validate_live_keypad(profile, sid, data)
            return sid
        # Both files are individually atomic. On ordinary failure restore the pair.
        # After a process crash any mismatch is refused instead of guessed.
        atomic_write(target, data)
        xml_written = False
        try:
            atomic_write(registry, new_xml)
            xml_written = True
            validate_live(sid)
            _validate_live_keypad(profile, sid, data)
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
    if is_shortcut_probe(profile) or len(entries[sid]) == 3:
        _verify_shared(root, entries)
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
        # A foreign shared rules file must not trap an unpublished profile.
        type_path = _type_path(root, sid)
        if sid == LAYER_SID:
            if type_path.exists() or type_path.is_symlink():
                return True
        else:
            if read_file(type_path) == ctrl_shortcuts.types_text().encode():
                return True
        rule_path = root / "rules/evdev.post"
        if rule_path.is_file() and not rule_path.is_symlink():
            raw_rules = read_file(rule_path)
            if raw_rules == _shared_rules({sid: None}):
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


def unpublish(profile, configured_sources, *, guard=None):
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
        probe = probe or len(entries.get(sid, ())) == 3
        if probe:
            _verify_shared(root, entries)
        if guard is not None:
            guard(entries)
        if sid not in entries:
            return sid
        old_rules = read_file(root / "rules/evdev.post") if probe else None
        del entries[sid]
        if probe:
            type_path = _type_path(root, sid)
            rules = root / "rules/evdev.post"
            old_type = read_file(type_path)
            changed = []
            try:
                if entries:
                    atomic_write(registry, registry_bytes(entries))
                else:
                    registry.unlink()
                changed.append((registry, previous_xml))
                for path, old in [(target, previous), (type_path, old_type)]:
                    path.unlink()
                    changed.append((path, old))
                new_rules = _shared_rules(entries)
                if new_rules is None:
                    rules.unlink()
                else:
                    atomic_write(rules, new_rules)
                changed.append((rules, old_rules))
                if CTRL_SID in entries or LAYER_SID in entries:
                    _verify_live_probes(entries)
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


def repair(profile, *, guard):
    """Restore only the exact registered payload from a readable local profile."""
    if is_shortcut_probe(profile) or profile.get("state_probe"):
        raise PublicationError("Experimental publications cannot be repaired automatically")
    sid = source_id(profile)
    root = user_root()
    data = publication_data(profile)
    types = publication_type_data(profile, sid, data)
    expected = (str(profile.get("name") or profile["id"]), digest(data))
    if types:
        expected += (digest(types),)
    _check_collisions(sid)
    with locked_root(root):
        registry = root / "rules/evdev.xml"
        entries, raw = read_registry(registry)
        if entries.get(sid) != expected:
            raise PublicationError("The original profile does not exactly match the verified registry; preserved")
        guard(entries)
        target = root / "symbols" / sid
        type_path = _type_path(root, sid)
        old_type = read_file(type_path)
        if not types and old_type is not None:
            raise PublicationError("Unregistered types file; preserved")
        changes = [(target, data, read_file(target))]
        if types:
            _verify_shared(root, entries, skip=(sid,), allow_missing_rules=True)
            rules = root / "rules/evdev.post"
            changes += [(type_path, types, old_type),
                        (rules, _shared_rules(entries), read_file(rules))]
        changes = [(path, new, old) for path, new, old in changes if new != old]
        if not changes:
            return sid, None
        validate(root, sid, data)
        # Recheck source/profile ownership and the artifacts immediately before writing.
        guard(entries)
        if read_file(registry) != raw or any(read_file(path) != old for path, _, old in changes):
            raise PublicationError("Publication changed during recovery; preserved")
        backup = Path(tempfile.mkdtemp(prefix=".uok-recovery-", dir=root))
        (backup / "evdev.xml").write_bytes(raw)
        for path, _, old in changes:
            if old is not None:
                (backup / (path.parent.name + "-" + path.name)).write_bytes(old)
        written = []
        try:
            if types:
                _type_path(root, sid, create=True)
            for path, new, old in changes:
                if read_file(path) != old:
                    raise PublicationError("Publication changed during recovery")
                atomic_write(path, new)
                written.append((path, new, old))
            validate_live(sid)
            _validate_native_keypad(sid, data)
            if profile.get("shortcuts"):
                symbols = data.decode()
                manual_shortcuts.verify_map(symbols, profile["shortcuts"],
                    manual_shortcuts.read_publication_plan(symbols), sid=sid, live=True)
            if types:
                _verify_shared(root, entries)
        except Exception as exc:
            try:
                for path, new, old in reversed(written):
                    if read_file(path) != new:
                        raise PublicationError("Concurrent change prevents rollback")
                    _restore(path, old)
            except Exception as rollback:
                raise PublicationError(f"Recovery failed and rollback incomplete: {rollback}; backup: {backup}") from exc
            raise PublicationError(f"Recovery failed; previous files restored; backup: {backup}: {exc}") from exc
    return sid, backup
