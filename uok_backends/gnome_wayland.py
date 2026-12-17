"""GNOME Wayland source bridge; never writes GNOME preferences or XKB maps."""
import ast
import json
import re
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


def _shortcut_call(method, *args):
    try:
        result = _call(method, *args)
        if result.returncode == 0:
            return ast.literal_eval(result.stdout.strip().replace("(true,)", "(True,)").replace("(false,)", "(False,)"))
    except (OSError, ValueError, SyntaxError, subprocess.TimeoutExpired):
        pass
    return None


def shortcuts_available():
    return _shortcut_call("ShortcutsAvailable") == (True,)


def reload_shortcuts():
    return _shortcut_call("ReloadShortcuts") == (True,)


def shortcut_token(sid):
    value = _shortcut_call("ShortcutToken", sid)
    return value[0] if isinstance(value, tuple) and len(value) == 1 and isinstance(value[0], str) else None


def refresh_source(sid):
    return _shortcut_call("RefreshSource", sid) == (True,)


def has_input_source(kind, sid):
    value = _shortcut_call("HasInputSource", kind, sid)
    return value[0] if isinstance(value, tuple) and len(value) == 1 and isinstance(value[0], bool) else None


def source_available(sid):
    return _shortcut_call("SourceAvailable", sid) == (True,)


def confirm_source(sid):
    for attempt in range(10):
        if source_available(sid):
            return True
        if attempt == 4:
            refresh_source(sid)
        if attempt < 9:
            time.sleep(0.1)
    return False


def confirm_shortcut_plan(sid, token):
    if not shortcuts_available() or not reload_shortcuts():
        return ActivationResult.fail("GNOME shortcut backend unavailable; update UOK and restart the session.")
    for attempt in range(10):
        if shortcut_token(sid) == token:
            return ActivationResult.ok_result()
        if attempt < 9:
            time.sleep(0.1)
    return ActivationResult.fail("GNOME did not load the requested shortcut plan", sid)


def setup_shortcuts():
    """Explicit, opt-in upgrade of UOK's own GNOME extensions only."""
    from .session import is_gnome_wayland
    from .system_xkb_install import strict_gnome_sources
    if not is_gnome_wayland():
        return ActivationResult.fail("Shortcut setup requires GNOME Wayland")
    try:
        version = subprocess.run(["gnome-shell", "--version"], text=True, capture_output=True, timeout=5)
        if version.returncode or not re.match(r"^GNOME Shell 50(?:\.|$)", version.stdout.strip()):
            return ActivationResult.fail("The shortcut backend is currently limited to GNOME Shell 50")
        def extensions(*args):
            return subprocess.run(["gnome-extensions", *args], text=True, capture_output=True, timeout=10)
        listed = extensions("list", "--enabled")
        if listed.returncode:
            return ActivationResult.fail("Cannot inspect enabled GNOME extensions")
        probes = {"state-probe@urownkeyboard", "group-probe@urownkeyboard"}
        for uuid in probes.intersection(listed.stdout.splitlines()):
            current = current_source()
            sources = strict_gnome_sources()
            if sources is None or current not in sources:
                return ActivationResult.fail("Cannot confirm the current keyboard before replacing a probe")
            if current[0] == "xkb" and current[1] in {"uok_state_probe", "uok_ctrl_probe", "uok_layers_probe"}:
                fallback = next((item for item in sources if item[0] == "xkb" and not item[1].startswith("uok_")), None)
                if fallback is None or not activate_source(*fallback).ok:
                    return ActivationResult.fail("Select a regular keyboard before replacing the experimental extension")
            result = extensions("disable", uuid)
            if result.returncode:
                return ActivationResult.fail("Cannot disable the old UOK experimental extension", result.stderr)
        result = extensions("enable", BRIDGE_UUID)
        if result.returncode:
            return ActivationResult.fail("Could not enable the UOK bridge. Log out, log in, then retry setup.", result.stderr)
        if shortcuts_available():
            return ActivationResult.ok_result("UOK shortcut backend available")
        return ActivationResult.ok_result("UOK bridge enabled. Log out and back in to load the updated shortcut backend.")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return ActivationResult.fail("Cannot set up GNOME shortcuts", str(exc))


def ime_properties(engine):
    value = _shortcut_call("GetIMEProperties", engine)
    if not isinstance(value, tuple) or len(value) != 1 or not isinstance(value[0], str):
        return None
    try:
        rows = json.loads(value[0])
    except ValueError:
        return None
    if not isinstance(rows, list) or not all(
        isinstance(row, dict) and isinstance(row.get("key"), str)
        and isinstance(row.get("label"), str) and row.get("type") in ("radio", "toggle")
        and isinstance(row.get("checked"), bool) for row in rows
    ):
        return None
    return rows


def set_ime_property(engine, key):
    return _shortcut_call("SetIMEProperty", engine, key) == (True,)


def ime_layout():
    value = _shortcut_call("GetIMELayout")
    return value[0] if isinstance(value, tuple) and len(value) == 1 and isinstance(value[0], str) else None


def activate_ime(engine, layout):
    if _shortcut_call("ActivateIME", engine, layout) != (True,):
        return ActivationResult.fail("No se pudo conservar el mapa XKB con el IME. Actualiza el puente GNOME 50 y vuelve a iniciar sesión.")
    for attempt in range(10):
        if current_source() == ("ibus", engine) and ime_layout() == layout:
            return ActivationResult.ok_result("Fuente IME y distribución XKB confirmadas")
        if attempt < 9:
            time.sleep(.15)
    return ActivationResult.fail("GNOME no confirmó el motor y mapa XKB solicitados.")
