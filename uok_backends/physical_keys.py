"""Shared XKB position vocabulary and read-only keycode discovery.

A keymap lists possible positions, not the physical devices connected to the
computer. Only a captured key event confirms that a position was pressed.
"""
from functools import lru_cache
import os
import re
import subprocess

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


def rows(names):
    """Order canonical row IDs; allow extra XKB positions without new tables."""
    names = {name for name in names if is_alphanumeric(name)}
    result = []
    for prefix, before, after in zip(ROW_PREFIXES, ("TLDE", None, None, "LSGT"),
                                     (None, None, "BKSL", None)):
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
    if name and re.fullmatch(r"FK(?:0[1-9]|1[0-2])", name):
        return "F" + str(int(name[2:]))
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
