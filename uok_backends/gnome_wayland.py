"""GNOME Wayland source bridge; never writes GNOME preferences or XKB maps."""
import ast
import json
import subprocess
import time

from .result import ActivationResult

INTERFACE = "org.urownkeyboard.InputSources"
OBJECT_PATH = "/org/urownkeyboard/InputSources"
BRIDGE_UUID = "input-source-bridge@urownkeyboard"


def _call(method, *args):
    return subprocess.run(
        ["gdbus", "call", "--session", "--dest", "org.gnome.Shell",
         "--object-path", OBJECT_PATH, "--method", INTERFACE + "." + method,
         "--timeout", "3", *(json.dumps(arg, ensure_ascii=False) for arg in args)],
        text=True, capture_output=True, timeout=4, check=False)


def _parse_source(raw):
    try:
        value = ast.literal_eval(raw.strip())
    except (ValueError, SyntaxError):
        return None
    if (isinstance(value, tuple) and len(value) == 2
            and all(isinstance(part, str) and part for part in value)):
        return value
    return None


def current_source():
    try:
        result = _call("GetCurrent")
        if result.returncode == 0:
            return _parse_source(result.stdout)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def activate_source(source_type, source_id):
    """Ask the Shell to select an exact source, then verify the reported state."""
    if not isinstance(source_type, str) or not source_type or not isinstance(source_id, str) or not source_id:
        return ActivationResult.fail("Invalid GNOME input source")
    try:
        result = _call("Activate", source_type, source_id)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return ActivationResult.fail("Cannot contact GNOME input source bridge", str(exc))
    if result.returncode != 0:
        return ActivationResult.fail(
            "GNOME input source bridge unavailable. Enable " + BRIDGE_UUID +
            " or use the native GNOME selector.", result.stderr.strip())
    if result.stdout.strip() != "(true,)":
        return ActivationResult.fail("GNOME did not accept the requested source", source_id)
    for attempt in range(5):
        if current_source() == (source_type, source_id):
            return ActivationResult.ok_result("GNOME source activated")
        if attempt < 4:
            time.sleep(0.1)
    return ActivationResult.fail("GNOME did not confirm the requested source", source_id)


def current_index():
    from .system_xkb_install import strict_gnome_sources
    sources = strict_gnome_sources()
    source = current_source()
    return sources.index(source) if sources is not None and source in sources else None


def set_current_index(index):
    """Compatibility for old internal callers; resolve the exact configured ID."""
    from .system_xkb_install import strict_gnome_sources
    sources = strict_gnome_sources()
    if sources is None or not isinstance(index, int) or not 0 <= index < len(sources):
        return False
    return activate_source(*sources[index]).ok


def verify_index(index):
    return current_index() == index
