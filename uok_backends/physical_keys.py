"""Shared XKB position vocabulary and read-only keycode discovery.

A keymap lists possible positions, not the physical devices connected to the
computer. Sysfs capabilities are hints, not proof of physical geometry.
Only a captured key event confirms that a position was pressed.
"""
from functools import lru_cache
import os
import re
import subprocess
import struct
from pathlib import Path

ROW_PREFIXES = ("AE", "AD", "AC", "AB")
_ALIASES = {
    f"{row}{i:02}": label
    for row, labels in zip(ROW_PREFIXES, ("1234567890", "QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"))
    for i, label in enumerate(labels, 1)
}
DISPLAY = dict(zip(("TLDE", "AE11", "AE12", "AD11", "AD12", "AC10", "AC11",
                    "BKSL", "LSGT", "AB08", "AB09", "AB10"),
                   ("`", "-", "=", "[", "]", ";", "'", "\\", "ISO", ",", ".", "/")))
# Presentation-only ISO template, used for fallback when no map can be read.
# No hardware keycodes are hard-coded.
ISO_POSITIONS = frozenset({"TLDE", "BKSL", "LSGT"} | {
    f"{row}{i:02}" for row, count in zip(ROW_PREFIXES, (12, 12, 11, 10))
    for i in range(1, count + 1)
})
_KEYCODE = re.compile(r"<([A-Za-z0-9_]{2,8})>\s*=\s*(\d+)\s*;")
_ROW_KEY = re.compile(r"A[EDCB]\d{2}")
_SPECIAL = {
    "ESC": "Escape", "TAB": "Tab", "RTRN": "Return", "SPCE": "Space",
    "BKSP": "BackSpace", "DELE": "Delete", "LEFT": "Left", "RGHT": "Right",
    "UP": "Up", "DOWN": "Down", "HOME": "Home", "END": "End",
}


def is_alphanumeric(name):
    return name in {"TLDE", "BKSL", "LSGT"} or bool(_ROW_KEY.fullmatch(name))


def label(name):
    return _ALIASES.get(name, name)


def display(name):
    return DISPLAY.get(name, label(name))


def rows(names, geometry="iso"):
    """Order canonical row IDs; allow extra XKB positions without new tables."""
    names = {name for name in names if is_alphanumeric(name)}
    result = []
    after_keys = (None, "BKSL", None, None) if geometry == "ansi" else (None, None, "BKSL", None)
    for prefix, before, after in zip(ROW_PREFIXES, ("TLDE", None, None, "LSGT"), after_keys):
        middle = sorted(name for name in names if name.startswith(prefix))
        result.append(tuple(([before] if before in names else []) + middle +
                            ([after] if after in names else [])))
    return tuple(result)


def parse_keycodes(text):
    """Parse numeric declarations, not aliases; conflicting codes are discarded."""
    by_code, ambiguous = {}, set()
    for name, raw in _KEYCODE.findall(text or ""):
        number = int(raw)
        if number in by_code and by_code[number] != name:
            ambiguous.add(number)
        by_code[number] = name
    return {code: name for code, name in by_code.items() if code not in ambiguous}


@lru_cache(maxsize=1)
def evdev_keycodes():
    """Canonical keycodes from the installed XKB evdev map (not device probing)."""
    from .shortcut_layers import Keymap
    source = (b'xkb_keymap { xkb_keycodes { include "evdev+aliases(qwerty)" }; '
              b'xkb_types { include "complete" }; xkb_compatibility { include "complete" }; '
              b'xkb_symbols { include "pc+us+inet(evdev)" }; };')
    try:
        with Keymap(source) as keymap:
            return keymap.keycodes()
    except (OSError, ValueError):
        return {}


@lru_cache(maxsize=1)
def supported_positions():
    codes = evdev_keycodes()
    return frozenset(name for name in codes.values() if is_alphanumeric(name)) or ISO_POSITIONS


def aliases():
    return {label(name): name for row in rows(supported_positions()) for name in row}


def session_keycodes():
    """Resolve capture keycodes without mistaking XWayland for native Wayland."""
    session = os.environ.get("XDG_SESSION_TYPE", "").lower()
    if session == "wayland" or (not session and os.environ.get("WAYLAND_DISPLAY")):
        return dict(evdev_keycodes())
    if session == "x11" or (not session and os.environ.get("DISPLAY")):
        display_name = os.environ.get("DISPLAY")
        if not display_name:
            return {}
        try:
            result = subprocess.run(["xkbcomp", "-xkb", display_name, "-"],
                                    capture_output=True, text=True, timeout=5)
            if result.returncode == 0:
                return parse_keycodes(result.stdout)
        except (OSError, subprocess.TimeoutExpired):
            pass
    # No guessed keycode fallback in X11 or an unknown session.
    return {}


def captured_label(code, keycodes):
    """A physical trigger is never inferred from its translated keysym."""
    name = keycodes.get(code)
    if name and is_alphanumeric(name) and name in supported_positions():
        return label(name)
    if name in _SPECIAL:
        return _SPECIAL[name]
    if name and is_function(name):
        return "F" + str(int(name[2:]))
    if name in KEYPAD_CODES:
        return name
    raise ValueError("No se pudo identificar una posición física compatible con ese código XKB")


def layout_positions(keycodes, symbols):
    """Positions shown in both editors: map-defined ISO + symbol-bearing extras.

    An evdev map may define spare JIS positions even on an ISO laptop.
    Do not infer the physical geometry from those declarations alone.
    """
    defined = set(keycodes.values())
    if not defined:
        defined = set(evdev_keycodes().values()) or set(ISO_POSITIONS)
    # Optional positions outside ISO are shown when the selected symbols
    # actually define them (or when captured separately by the editor).
    names = (defined & ISO_POSITIONS) | {
        name for name, values in symbols.items()
        if name in defined and any(value not in ("NoSymbol", "VoidSymbol", "") for value in values)
    }
    return frozenset(name for name in names if is_alphanumeric(name))


# Standard PC keypad geometry: (XKB position, label, column, row, width, height).
KEYPAD = (
    ("NMLK", "Num", 0, 0, 1, 1), ("KPDV", "/", 1, 0, 1, 1),
    ("KPMU", "*", 2, 0, 1, 1), ("KPSU", "-", 3, 0, 1, 1),
    ("KP7", "7", 0, 1, 1, 1), ("KP8", "8", 1, 1, 1, 1),
    ("KP9", "9", 2, 1, 1, 1), ("KPAD", "+", 3, 1, 1, 2),
    ("KP4", "4", 0, 2, 1, 1), ("KP5", "5", 1, 2, 1, 1),
    ("KP6", "6", 2, 2, 1, 1), ("KP1", "1", 0, 3, 1, 1),
    ("KP2", "2", 1, 3, 1, 1), ("KP3", "3", 2, 3, 1, 1),
    ("KPEN", "Enter", 3, 3, 1, 2), ("KP0", "0", 0, 4, 2, 1),
    ("KPDL", ".", 2, 4, 1, 1),
)
KEYPAD_CODES = frozenset(item[0] for item in KEYPAD)


def is_function(name):
    return bool(re.fullmatch(r"FK(?:0[1-9]|1[0-9]|2[0-4])", name))


def parse_capabilities(text, word_bits=struct.calcsize("L") * 8):
    """Linux sysfs bitmaps are hexadecimal words, most significant first."""
    result = set()
    for i, word in enumerate(reversed(text.split())):
        value = int(word, 16)
        if value < 0 or value.bit_length() > word_bits:
            raise ValueError("Invalid input capability bitmap")
        result.update(i * word_bits + bit for bit in range(value.bit_length())
                      if value & (1 << bit))
    return result


def _device_group(device):
    """Match interfaces of a physical peripheral without using device names."""
    for parent in (device, *device.parents):
        if (parent / "idVendor").is_file() and (parent / "idProduct").is_file():
            return ("usb", str(parent))
    try:
        # Composite devices commonly expose .../input0 and .../input1.
        phys = (device / "phys").read_text().strip()
    except OSError:
        return None
    if not phys:
        return None
    return ("phys", re.sub(r"/input\d+$", "", phys))


def hardware_inventory(root=Path("/sys/class/input")):
    """Read advertised capabilities by device, never input events.

    None means unknown. Keep associated interfaces together, but never merge
    unrelated devices into a single inferred physical keyboard. No device
    identifiers, names, serial numbers or paths leave this function.
    """
    codes = evdev_keycodes()
    if not codes:
        return None
    devices = []
    for path in sorted(root.glob("event*/device/capabilities/key")):
        try:
            # uinput/virtual remappers often advertise every possible key.
            # Their capabilities cannot describe the attached physical devices.
            resolved = path.resolve()
            if "virtual" in resolved.parts and "devices" in resolved.parts:
                continue
            keys = parse_capabilities(path.read_text())
        except (OSError, ValueError):
            continue
        keyboard = {28, 30, 44, 57} <= keys or {71, 72, 73, 79, 80, 81, 82} <= keys
        device = resolved.parent.parent
        group = _device_group(device) or ("unassociated", str(device))
        devices.append((keyboard, group, {codes[k + 8] for k in keys if k + 8 in codes}))
    known_groups = {group for keyboard, group, _ in devices if keyboard}
    keyboards = {}
    for _, group, names in devices:
        if group in known_groups:
            keyboards.setdefault(group, set()).update(names)
    return tuple(frozenset(names) for names in keyboards.values()) or None


def advertised_positions(inventory):
    return frozenset().union(*inventory) if inventory else None


def hardware_positions(root=Path("/sys/class/input")):
    """Compatibility: union of advertised positions for the editing views."""
    return advertised_positions(hardware_inventory(root))


def inventory_has_numeric_keypad(inventory):
    """All ten digits must belong to one device, not the combined inventory."""
    return any(has_numeric_keypad(device) for device in inventory or ())


def broad_function_capabilities(advertised):
    """All 24 slots usually describe a controller vocabulary, not keycaps.

    Treat such a report conservatively; a real extended keyboard can still
    confirm extra positions by capture. Never classify it as virtual on this
    basis alone.
    """
    return advertised is not None and {f"FK{i:02}" for i in range(1, 25)} <= advertised


def hardware_report(root=Path("/sys/class/input")):
    inventory = hardware_inventory(root)
    if not inventory:
        return "Keyboard hardware: unknown (no readable keyboard capabilities)"
    lines = ["Keyboard hardware: advertised positions, not verified physical geometry",
             f"Keyboard device groups: {len(inventory)}"]
    for index, keys in enumerate(inventory, 1):
        alpha = sorted(key for key in keys if is_alphanumeric(key))
        functions = sorted(key for key in keys if is_function(key))
        keypad = sorted(keys & KEYPAD_CODES)
        lines.extend([f"Device {index}:",
                      "  Alphanumeric: " + (", ".join(alpha) or "none"),
                      "  Function positions: " + (", ".join(functions) or "none"),
                      "  Keypad positions: " + (", ".join(keypad) or "none"),
                      "  Ten keypad digits advertised: " + ("yes" if has_numeric_keypad(keys) else "no"),
                      "  Other positions: " + (", ".join(sorted(keys - set(alpha) - set(functions) - set(keypad))) or "none")])
    if any(broad_function_capabilities(keys) for keys in inventory):
        lines.append("Broad function capabilities: all F1-F24 advertised; extended keys require capture in the editor")
    if any({"LSGT", "AE13", "AB11"} <= keys for keys in inventory):
        lines.append("Geometry ambiguous: ISO and JIS positions advertised together")
    lines.append("Automatic keypad: " + ("yes" if inventory_has_numeric_keypad(inventory) else "no")
                 + " (advertised, not physically confirmed)")
    return "\n".join(lines)


def media_position(code, symbols):
    """Media key on a separate XKB position, not an ordinary remapped key."""
    if is_function(code) or is_alphanumeric(code) or code in KEYPAD_CODES:
        return False
    if code in _SPECIAL or code in {"CAPS", "LFSH", "RTSH", "LCTL", "RCTL",
                                   "LALT", "RALT", "LWIN", "RWIN", "MENU",
                                   "INS", "PGUP", "PGDN"}:
        return False
    return any(s.startswith("XF86") for s in symbols)


def native_special_editability(codes):
    """Probe normal XKB include order, without changing any installed map."""
    return _native_special_editability(tuple(sorted(set(codes))))


@lru_cache(maxsize=32)
def _native_special_editability(codes):
    if not codes:
        return frozenset()
    from .shortcut_layers import Keymap
    known = set(evdev_keycodes().values())
    codes = tuple(code for code in codes if code in known and re.fullmatch(r"[A-Z0-9_]{2,8}", code))
    declarations = " ".join(f"key <{code}> {{ [ F35 ] }};" for code in codes)
    source = ('xkb_keymap { xkb_keycodes { include "evdev+aliases(qwerty)" }; '
              'xkb_types { include "complete" }; xkb_compatibility { include "complete" }; '
              'xkb_symbols { include "pc+us" ' + declarations + ' include "inet(evdev)" }; };')
    try:
        with Keymap(source.encode()) as keymap:
            return frozenset(code for code in codes
                             if keymap.sample(code, (False,) * 6)[0] == "F35")
    except (OSError, ValueError):
        return None  # Unknown is not proof of equivalence or remappability.


def function_row(advertised, captured=(), *, symbols=None):
    """Expose only function/media positions the native editor can modify."""
    positions = ({f"FK{i:02}" for i in range(1, 13)}
                 if advertised is None else set(advertised))
    if broad_function_capabilities(advertised):
        # A controller advertising every function slot is insufficient evidence
        # of a physical extended or media row. Capture can add editable keys.
        positions &= {f"FK{i:02}" for i in range(1, 13)}
    positions.update(captured)
    symbols = symbols or {}
    codes = [code for code in sorted(positions) if is_function(code)]
    codes += [code for code in sorted(positions) if media_position(code, symbols.get(code, ()))]
    # Fail closed if capability probing is unavailable. Neither advertised
    # nor manually captured positions prove that inet preserves an edit.
    editable = native_special_editability(codes) or frozenset()
    return [(code, shortcut_label(code) if is_function(code) else code, 1.0)
            for code in codes if code in editable]


_MEDIA_NAMES = {
    "XF86Tools": "Tools", "XF86AudioMicMute": "Mic mute",
    "XF86TouchpadToggle": "Pad toggle", "XF86TouchpadOn": "Pad on",
    "XF86TouchpadOff": "Pad off", "XF86Assistant": "Assistant",
    "XF86AudioMute": "Mute", "XF86AudioLowerVolume": "Vol −",
    "XF86AudioRaiseVolume": "Vol +", "XF86AudioPlay": "Play",
    "XF86AudioPause": "Pause", "XF86AudioStop": "Stop",
    "XF86AudioNext": "Next", "XF86AudioPrev": "Prev",
    "XF86MonBrightnessUp": "Luz +", "XF86MonBrightnessDown": "Luz −",
}


def function_symbol_label(symbol):
    if symbol in _MEDIA_NAMES:
        return _MEDIA_NAMES[symbol]
    if symbol.startswith("XF86Launch"):
        return "Launch " + symbol.removeprefix("XF86Launch")
    if symbol.startswith("XF86Switch_VT_"):
        return "VT " + symbol.removeprefix("XF86Switch_VT_")
    return symbol.removeprefix("XF86")


def function_key_legend(code, symbols, *, output=None):
    """Shared presentation, preserving physical identity and unknown outputs.

    A nominal F-number is not evidence that the hardware has a key bearing
    that legend. Missing XKB symbols must not turn into a fictional F output.
    """
    nominal = shortcut_label(code) if is_function(code) else code
    # Do not present an FK13 position as a real F13 output when its
    # compiled assignment is a different symbol (or no symbol at all).
    identity = nominal if nominal in symbols else code
    # The first four ordinary editing levels are distinct from special
    # XKB types (e.g. the fifth Ctrl+Alt virtual-terminal switch level).
    values = tuple(dict.fromkeys(s for s in symbols[:4] if s not in {"NoSymbol", "VoidSymbol", ""}))
    if output is not None:
        values = () if output in {"NoSymbol", "VoidSymbol", ""} else (output,)
    if values == (identity,):
        return identity
    return identity + "\n" + (" / ".join(map(function_symbol_label, values)) if values else "—")


def function_key_tooltip(code, symbols, *, advertised=None, captured=False):
    if captured:
        evidence = "Posición capturada en el editor"
    elif advertised is not None and code in advertised:
        evidence = "Anunciada por el dispositivo; presencia y serigrafía no verificadas"
    elif advertised is None:
        evidence = "Hardware desconocido; posición de la plantilla"
    else:
        evidence = "Posición no anunciada por el hardware"
    values = [s for s in symbols if s not in {"NoSymbol", "VoidSymbol", ""}]
    return (f"Posición XKB: <{code}>\n{evidence}\n"
            "Símbolos XKB: " + (" / ".join(dict.fromkeys(values)) or "Sin símbolo asignado"))


def has_numeric_keypad(advertised):
    # All ten digits are necessary to infer the standard lateral block.
    return advertised is not None and {f"KP{i}" for i in range(10)} <= advertised


# These are conventional templates, not a claim about a device's shape.
GEOMETRIES = {
    "auto": "Automática",
    "map": "Distribución XKB",
    "ansi": "ANSI",
    "iso": "ISO",
    "jis": "JIS",
}
_CORE = frozenset(f"{row}{i:02}" for row, count in zip(("AD", "AC", "AB"), (10, 9, 7))
                  for i in range(1, count + 1))


def visible_positions(keycodes, symbols, advertised=None, captured=(), geometry="auto"):
    """Select the editing view, independently of profile/compiler capabilities.

    Map mode preserves portability, even for keys not on the current device.
    Automatic mode trusts the ordinary advertised alphabetic block, but
    extra positions outside ISO require an actual symbol in the selected map
    or explicit capture. A controller can advertise ISO and JIS together.
    Captured positions always remain reachable, including in manual templates.
    """
    mapped = layout_positions(keycodes, symbols)
    available = set(keycodes.values()) or set(evdev_keycodes().values()) or set(ISO_POSITIONS)
    if geometry == "auto":
        if advertised is not None and _CORE <= advertised:
            shown = {name for name in advertised if is_alphanumeric(name)} & available
            shown &= ISO_POSITIONS | mapped
        else:
            shown = mapped
    elif geometry == "map":
        shown = mapped
    elif geometry in ("ansi", "iso", "jis"):
        template = ISO_POSITIONS
        if geometry == "ansi":
            template = template - {"LSGT"}
        elif geometry == "jis":
            # JIS-specific positions are available only in the installed map.
            template = (template - {"LSGT"}) | {"AE13", "AB11"}
        shown = template & available
    else:
        raise ValueError("Unknown keyboard geometry")
    return frozenset(shown) | {name for name in captured if is_alphanumeric(name)}


def shortcut_label(name):
    if is_function(name):
        return "F" + str(int(name[2:]))
    if name in KEYPAD_CODES:
        return name
    return _SPECIAL.get(name, label(name))


def shortcut_display(name):
    if name == "NMLK":
        return "Num Lock"
    if name in KEYPAD_CODES:
        return "Num " + next(item[1] for item in KEYPAD if item[0] == name)
    return _SPECIAL.get(name, display(name)) if not is_function(name) else shortcut_label(name)


def row_geometry(geometry, positions):
    """Use a conventional row arrangement; this is not physical measurement."""
    if geometry in {"ansi", "iso", "jis"}:
        return geometry
    if "LSGT" in positions:
        return "iso"
    if {"AE13", "AB11"} & set(positions):
        return "jis"
    if "LSGT" not in positions and _CORE <= positions:
        return "ansi"
    return "iso"


# Geometry decoration is presentation only. Row membership comes from the
# shared XKB position model, not separate lists of letter positions.
_ROW_FRAMES = (
    ((("ESC", "Esc", 1.0),), (("BKSP", "⌫", 1.6),)),
    ((("TAB", "Tab", 1.4),), (("RTRN", "Enter", 1.5),)),
    ((("CAPS", "Caps", 1.7),), ()),
    ((("LFSH", "Shift", 1.25),), (("RTSH", "Shift", 1.8),)),
)
_BOTTOM_ROW = (("LCTL", "Ctrl", 1.25), ("LWIN", "Super", 1.25),
               ("LALT", "Alt", 1.25), ("SPCE", "Space", 5.5),
               ("RALT", "AltGr", 1.25), ("RWIN", "Super", 1.25),
               ("MENU", "Menu", 1.25), ("RCTL", "Ctrl", 1.25))
_EDITOR_LABELS = {"TLDE": "º", "AE11": "'", "AE12": "¡", "AD11": "`",
                  "AD12": "+", "AC10": "Ñ", "AC11": "´", "BKSL": "Ç",
                  "LSGT": "<", "AB10": "-"}


def layout_rows(positions, geometry="iso"):
    frames = list(_ROW_FRAMES)
    if geometry == "ansi":
        frames[1] = (frames[1][0], ())
        frames[2] = (frames[2][0], (("RTRN", "Enter", 2.15),))
        frames[3] = ((("LFSH", "Shift", 2.25),), frames[3][1])
    return [before + tuple((key, _EDITOR_LABELS.get(key, display(key)), 1.0)
                           for key in row) + after
            for row, (before, after) in zip(rows(positions, geometry), frames)] + [_BOTTOM_ROW]



def key_width(units):
    return int(54 * units) + 12


def wrap_key_items(items, layout):
    """Stable function/additional rows: wrapping never depends on zoom."""
    def width(row):
        return sum(key_width(item[2]) for item in row) + 6 * max(0, len(row)-1)
    limit = max((width(row) for row in layout), default=0)
    result, current = [], []
    for item in items:
        if current and width(current + [item]) > limit:
            result.append(current)
            current = []
        current.append(item)
    if current:
        result.append(current)
    return result
