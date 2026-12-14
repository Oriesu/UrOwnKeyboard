#!/usr/bin/env python3
"""Read-only multi-modifier XKB experiment; never publishes or activates."""
import argparse
import ctypes as C
import itertools
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from uok_backends.shortcut_layers import Keymap, compile_map

KEYS = {
    "LCTL": ("Control_L", "Control"),
    "RCTL": ("Control_R", "Control"),
    "LALT": ("Alt_L", "Mod1"),
    "LWIN": ("Super_L", "Mod4"),
    "RWIN": ("Super_R", "Mod4"),
}
STRATEGIES = ("relative", "absolute", "base-only")


def variant(original, strategy):
    for key, (symbol, mod) in KEYS.items():
        lines = []
        for g in range(1, 4):
            action = f"SetMods(modifiers={mod})"
            if strategy != "base-only" or g == 1:
                group = "2" if strategy == "absolute" else "+1"
                action = "{ " + action + ", SetGroup(group=" + group + ") }"
            lines.extend([
                f'type[Group{g}] = "ONE_LEVEL"',
                f'symbols[Group{g}] = [ {symbol} ]',
                f'actions[Group{g}] = [ {action} ]',
            ])
        replacement = "key <" + key + "> {\n    " + ",\n    ".join(lines) + "\n};"
        original, n = re.subn(r"key\s+<" + key + r">\s*\{.*?\};",
                               lambda _: replacement, original, flags=re.S)
        if n != 1:
            raise ValueError(f"Expected one compiled definition for {key}, got {n}")
    return original.encode()


def inspect(km, events):
    lib = km.lib
    lib.xkb_state_serialize_layout.argtypes = [C.c_void_p, C.c_int]
    lib.xkb_state_serialize_layout.restype = C.c_uint
    lib.xkb_state_key_get_one_sym.argtypes = [C.c_void_p, C.c_uint]
    lib.xkb_state_key_get_one_sym.restype = C.c_uint
    lib.xkb_state_mod_name_is_active.argtypes = [C.c_void_p, C.c_char_p, C.c_int]
    lib.xkb_state_mod_name_is_active.restype = C.c_int
    state = lib.xkb_state_new(km.map)
    if not state:
        raise ValueError("Cannot create XKB state")
    def keycode(key):
        n = lib.xkb_keymap_key_by_name(km.map, key.encode())
        if n == 0xffffffff:
            raise ValueError(f"Missing key {key}")
        return n
    def snapshot():
        return (lib.xkb_state_serialize_layout(state, 128),
                km.name(lib.xkb_state_key_get_one_sym(state, keycode("AB02"))),
                frozenset(m for m in ("Control", "Mod1", "Mod4")
                          if lib.xkb_state_mod_name_is_active(state, m.encode(), 8) > 0))
    try:
        out = [snapshot()]
        for key, down in events:
            lib.xkb_state_update_key(state, keycode(key), int(down))
            out.append(snapshot())
        return out
    finally:
        lib.xkb_state_unref(state)


def scenarios():
    for key in KEYS:
        yield [(key, True), (key, False)]
    for a, b in itertools.permutations(KEYS, 2):
        for first, last in ((a, b), (b, a)):
            yield [(a, True), (b, True), (first, False), (last, False)]
    # Include three simultaneous modifiers and both release orders.
    for release in itertools.permutations(("LCTL", "LALT", "LWIN")):
        yield [(k, True) for k in ("LCTL", "LALT", "LWIN")] + [(k, False) for k in release]
    yield [("RALT", True), ("RALT", False)]
    for a in KEYS:
        for first, second in ((a, "RALT"), ("RALT", a)):
            for up1, up2 in ((first, second), (second, first)):
                yield [(first, True), (second, True), (up1, False), (up2, False)]


def check(km, original, cases, base_sym, ref_sym):
    failures = []
    for events in cases:
        got = inspect(km, events)
        baseline = inspect(original, events)
        held = set()
        for i, (key, down) in enumerate(events, 1):
            if down:
                held.add(key)
            else:
                held.remove(key)
            active = held.intersection(KEYS)
            # AltGr takes priority and retains original layout/symbols.
            ref = bool(active) and "RALT" not in held
            expected_group = int(ref)
            expected_sym = ref_sym if ref else (baseline[i][1] if "RALT" in held else base_sym)
            expected_mods = frozenset(KEYS[k][1] for k in active)
            expected = (expected_group, expected_sym, expected_mods)
            if got[i] != expected:
                failures.append((events, i, expected, got[i]))
                break
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--layout", default="uok_dvorak_esprog")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_]+", args.layout):
        parser.error("Use a single layout ID")
    data = compile_map(args.layout + ",us,es")
    cases = list(scenarios())
    with Keymap(data) as original:
        base_sym = inspect(original, [])[0][1]
        with Keymap(compile_map("us")) as reference:
            ref_sym = inspect(reference, [])[0][1]
        print(f"Base AB02={base_sym}; US AB02={ref_sym}; {len(cases)} sequences")
        winners = []
        for strategy in STRATEGIES:
            with Keymap(variant(data.decode(), strategy)) as km:
                failures = check(km, original, cases, base_sym, ref_sym)
            print(f"\n{strategy}: {len(cases)-len(failures)}/{len(cases)} passed")
            for events, i, expected, actual in failures[:6]:
                trace = " ".join(k + ("+" if d else "-") for k,d in events)
                print(f"  {trace} (step {i}): expected {expected}; got {actual}")
            if not failures:
                winners.append(strategy)
        print("\nSafe candidate:", ", ".join(winners) or "none")
        print("No files or active input sources changed.")
        return 0 if winners else 1


if __name__ == "__main__":
    sys.exit(main())
