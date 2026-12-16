#!/usr/bin/env python3
"""Isolated configurable XKB shortcut-layer experiment.

Reads the original and the reference through libxkbcommon rather than guessing
keysyms. Does not publish files, change GSettings, or call keyd.
"""
import argparse
import ctypes as C
import ctypes.util
import itertools
import json
import re
import subprocess
import tempfile
from pathlib import Path
from contextlib import contextmanager

from . import ctrl_shortcuts, physical_keys

PROBE_ID = "uok_layers_probe"
BASE_ID = "uok_layers_original"
REFERENCES = {"qwerty": "us", "qwertz": "de", "azerty": "fr"}
LAYERS = ("ctrl", "alt", "super", "ctrl_alt")
MODS = ("Shift", "Lock", "Control", "Alt", "Super", "LevelThree")
# XKB virtual modifiers have real encodings in standard evdev maps.
REAL = {"Shift": "Shift", "Lock": "Lock", "Control": "Control",
        "Alt": "Mod1", "Super": "Mod4", "LevelThree": "Mod5"}
PHYSICAL = physical_keys.ISO_POSITIONS  # legacy isolated experiment only
KEY_RE = ctrl_shortcuts.KEY_RE
SYMBOL_RE = ctrl_shortcuts.SYMBOL_RE
STATES = tuple(itertools.product((False, True), repeat=len(MODS)))


def normal_state(state):
    shift, lock, _, _, _, level3 = state
    return (shift, lock, False, False, False, level3)


def shortcut_layer(state):
    _, _, ctrl, alt, super_, level3 = state
    if level3 or (super_ and (ctrl or alt)):
        return None
    return {(True, False, False): "ctrl",
            (False, True, False): "alt",
            (False, False, True): "super",
            (True, True, False): "ctrl_alt"}.get((ctrl, alt, super_))


def validate_options(reference, layers, overrides):
    if reference not in REFERENCES:
        raise ValueError("Unknown reference layout")
    if not layers or len(set(layers)) != len(layers) or set(layers) - set(LAYERS):
        raise ValueError("Choose distinct supported layers")
    if not isinstance(overrides, dict) or set(overrides) - set(layers):
        raise ValueError("Overrides must refer to enabled layers")
    for layer, mapping in overrides.items():
        if not isinstance(mapping, dict) or set(mapping) - PHYSICAL:
            raise ValueError(f"{layer}: invalid physical key")
        for key, pair in mapping.items():
            if pair is not None and (not isinstance(pair, list) or len(pair) != 2 or
                                    not all(isinstance(s, str) and SYMBOL_RE.fullmatch(s)
                                            and s != "NoSymbol" for s in pair)):
                raise ValueError(f"{layer}/{key}: expected two keysyms or null")


def compile_map(layout, root=None):
    cmd = ["xkbcli", "compile-keymap"]
    if root is not None:
        cmd.extend(["--include", str(root), "--include-defaults"])
    cmd.extend(["--rules", "evdev", "--layout", layout])
    result = subprocess.run(cmd, capture_output=True, timeout=30)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace")[:2000])
    return result.stdout


class Keymap:
    """Minimal read-only libxkbcommon state inspection."""
    def __init__(self, data):
        library = ctypes.util.find_library("xkbcommon")
        if not library:
            raise ValueError("libxkbcommon is required")
        self.lib = C.CDLL(library)
        signatures = {
            "xkb_context_new": ([C.c_int], C.c_void_p),
            "xkb_context_unref": ([C.c_void_p], None),
            "xkb_keymap_new_from_string": ([C.c_void_p, C.c_char_p, C.c_int, C.c_int], C.c_void_p),
            "xkb_keymap_unref": ([C.c_void_p], None),
            "xkb_keymap_min_keycode": ([C.c_void_p], C.c_uint),
            "xkb_keymap_max_keycode": ([C.c_void_p], C.c_uint),
            "xkb_keymap_key_get_name": ([C.c_void_p, C.c_uint], C.c_char_p),
            "xkb_keymap_key_by_name": ([C.c_void_p, C.c_char_p], C.c_uint),
            "xkb_keymap_mod_get_index": ([C.c_void_p, C.c_char_p], C.c_uint),
            "xkb_state_new": ([C.c_void_p], C.c_void_p),
            "xkb_state_unref": ([C.c_void_p], None),
            "xkb_state_update_key": ([C.c_void_p, C.c_uint, C.c_int], C.c_int),
            "xkb_state_update_mask": ([C.c_void_p] + [C.c_uint]*6, C.c_int),
            "xkb_state_key_get_syms": ([C.c_void_p, C.c_uint, C.POINTER(C.POINTER(C.c_uint))], C.c_int),
            "xkb_state_mod_index_is_consumed2": ([C.c_void_p, C.c_uint, C.c_uint, C.c_int], C.c_int),
            "xkb_keysym_get_name": ([C.c_uint, C.c_char_p, C.c_size_t], C.c_int),
            "xkb_keysym_from_name": ([C.c_char_p, C.c_int], C.c_uint),
        }
        for name, (args, ret) in signatures.items():
            fn = getattr(self.lib, name)
            fn.argtypes, fn.restype = args, ret
        self.ctx = self.lib.xkb_context_new(0)
        if not self.ctx:
            raise ValueError("Cannot create XKB context")
        self.map = self.lib.xkb_keymap_new_from_string(self.ctx, data, 1, 0)
        if not self.map:
            self.lib.xkb_context_unref(self.ctx)
            raise ValueError("Cannot read compiled XKB keymap")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.lib.xkb_keymap_unref(self.map)
        self.lib.xkb_context_unref(self.ctx)

    def keycodes(self):
        lib = self.lib
        first = lib.xkb_keymap_min_keycode(self.map)
        last = lib.xkb_keymap_max_keycode(self.map)
        return {code: name.decode() for code in range(first, last + 1)
                if (name := lib.xkb_keymap_key_get_name(self.map, code))}

    def canonical(self, symbol):
        value = self.lib.xkb_keysym_from_name(symbol.encode(), 0)
        if not value:
            raise ValueError(f"Unknown keysym: {symbol}")
        return self.name(value)

    def name(self, value):
        if not value:
            return "NoSymbol"
        buffer = C.create_string_buffer(128)
        if self.lib.xkb_keysym_get_name(value, buffer, len(buffer)) <= 0:
            raise ValueError("Cannot resolve keysym")
        return buffer.value.decode()

    def sample(self, key, state, group=0, *, logical_lock=False, numlock=False):
        lib = self.lib
        code = lib.xkb_keymap_key_by_name(self.map, key.encode())
        if code == 0xffffffff:
            return "NoSymbol", ()
        current = lib.xkb_state_new(self.map)
        if not current:
            raise ValueError("Cannot create XKB state")
        try:
            if group or logical_lock:
                locked = 0
                if logical_lock and state[1]:
                    index = lib.xkb_keymap_mod_get_index(self.map, b"Lock")
                    if index == 0xffffffff:
                        raise ValueError("Missing logical Lock modifier")
                    locked = 1 << index
                lib.xkb_state_update_mask(current, 0, 0, locked, 0, 0, group)
            if numlock:
                # Replay Num Lock only in this isolated state. The live
                # desktop, its LEDs and modifier locks are not affected.
                numkey = lib.xkb_keymap_key_by_name(self.map, b"NMLK")
                if numkey == 0xffffffff:
                    raise ValueError("Missing Num Lock key")
                lib.xkb_state_update_key(current, numkey, 1)
                lib.xkb_state_update_key(current, numkey, 0)
            for mod, on, physical in zip(MODS, state, ("LFSH", "CAPS", "LCTL", "LALT", "LWIN", "RALT")):
                if on and not (logical_lock and mod == "Lock"):
                    mod_key = lib.xkb_keymap_key_by_name(self.map, physical.encode())
                    if mod_key == 0xffffffff:
                        raise ValueError(f"Missing modifier key: {physical}")
                    lib.xkb_state_update_key(current, mod_key, 1)
                    if mod == "Lock":
                        lib.xkb_state_update_key(current, mod_key, 0)
            syms = C.POINTER(C.c_uint)()
            count = lib.xkb_state_key_get_syms(current, code, C.byref(syms))
            if count > 1:
                raise ValueError(f"{key}: multiple simultaneous keysyms not supported")
            preserved = []
            for mod, on in zip(MODS, state):
                if not on:
                    continue
                idx = lib.xkb_keymap_mod_get_index(self.map, REAL[mod].encode())
                if idx != 0xffffffff and lib.xkb_state_mod_index_is_consumed2(current, code, idx, 0) == 0:
                    preserved.append(mod)
            return self.name(syms[0] if count else 0), tuple(preserved)
        finally:
            lib.xkb_state_unref(current)


def key_plan(key, base, reference, layers, overrides):
    """Choose one keysym and the unconsumed modifiers for every state."""
    normal = {s: base.sample(key, s) for s in STATES if s == normal_state(s)}
    refs = [reference.sample(key, (shift, False, False, False, False, False))[0]
            for shift in (False, True)]
    table = {}
    for state in STATES:
        shift = state[0]
        layer = shortcut_layer(state)
        base_sym, base_preserved = normal[normal_state(state)]
        pair = overrides.get(layer, {}).get(key, refs) if layer in layers else None
        if pair is not None and pair[int(shift)] != "NoSymbol":
            sym = reference.canonical(pair[int(shift)])
            preserve = tuple(mod for mod, on in zip(MODS, state)
                             if on and mod in ("Shift", "Control", "Alt", "Super"))
        else:
            sym = base_sym
            preserve = tuple(mod for mod, on in zip(MODS, state)
                             if on and (mod in base_preserved or mod in ("Control", "Alt", "Super")))
        table[state] = (sym, preserve)
    return table


def emit_key(key, table, *, prefix="UOK_LAYERS_", real_mods=False):
    names = tuple(REAL[m] for m in MODS) if real_mods else MODS
    levels = []
    name = prefix + key
    lines = [f'    type "{name}" {{', "        modifiers = " + "+".join(names) + ";"]
    for state, (symbol, preserved) in table.items():
        if symbol not in levels:
            levels.append(symbol)
        mask = "+".join(mod for mod, on in zip(names, state) if on) or "None"
        lines.append(f"        map[{mask}] = Level{levels.index(symbol) + 1};")
        if preserved:
            if real_mods:
                preserved = tuple(REAL[m] for m in preserved)
            lines.append(f"        preserve[{mask}] = {'+'.join(preserved)};")
    if len(levels) > 8:
        raise ValueError(f"{key}: exceeds conservative eight-level limit")
    lines.append("    };")
    declaration = (f'replace key <{key}> {{ type[Group1] = "{name}", '
                   f'symbols[Group1] = [ {", ".join(levels)} ] }};')
    return declaration, "\n".join(lines)


def rules_text():
    return ("// UOK experimental configurable shortcut layers\n"
            "! layout = types\n" + PROBE_ID + " = +" + PROBE_ID + "(basic)\n"
            + "".join(f"! layout[{i}] = types\n{PROBE_ID} = +{PROBE_ID}(basic)\n"
                      for i in range(1, 5)))


def generate(original, base, reference, layers, overrides):
    if len(re.findall(r'\bxkb_symbols\s+"[^"]+"\s*\{', original)) != 1:
        raise ValueError("Expected exactly one xkb_symbols section")
    tables = {}
    types = []
    pieces = re.split(r"(//[^\n]*|/\*[\s\S]*?\*/)", original)
    declared = set()

    def replace(match):
        key = match.group(1)
        if key not in PHYSICAL:
            return match.group(0)
        if key in tables:
            raise ValueError(f"Duplicate key {key}")
        levels = [value.strip() for value in match.group(2).split(",")]
        if not 1 <= len(levels) <= 4 or not all(SYMBOL_RE.fullmatch(s) for s in levels):
            raise ValueError(f"{key}: expected one to four explicit keysyms")
        table = key_plan(key, base, reference, layers, overrides)
        declaration, type_text = emit_key(key, table)
        tables[key] = table
        types.append(type_text)
        return declaration

    for i, piece in enumerate(pieces):
        if i % 2:
            continue
        declared.update(re.findall(r"\bkey\s+<([A-Z0-9]+)>", piece))
        pieces[i] = KEY_RE.sub(replace, piece)
    if (declared & PHYSICAL) != set(tables):
        raise ValueError("Unsupported explicit alphanumeric key declaration")
    if not tables:
        raise ValueError("No supported explicit alphanumeric keys")
    for mapping in overrides.values():
        if set(mapping) - set(tables):
            raise ValueError("Override refers to a key not explicitly defined in the source")
    types_text = ('default partial xkb_types "basic" {\n'
                  '    virtual_modifiers Alt, Super, LevelThree;\n'
                  + "\n".join(types) + "\n};\n")
    return "".join(pieces), types_text, tables


def verify(keymap, tables, group=0):
    for key, table in tables.items():
        for state, expected in table.items():
            actual = keymap.sample(key, state, group)
            if actual != expected:
                mask = "+".join(m for m, on in zip(MODS, state) if on) or "None"
                raise ValueError(f"{key}/{mask}: expected {expected}, got {actual}")


def prepare_probe(original, reference="qwerty", layers=LAYERS, overrides=None):
    """Return generated files and verified state tables without publishing."""
    overrides = {} if overrides is None else overrides
    validate_options(reference, layers, overrides)
    with tempfile.TemporaryDirectory(prefix="uok-layers-") as directory:
        root = Path(directory)
        for folder in ("symbols", "types", "rules"):
            (root / folder).mkdir()
        (root / "symbols" / BASE_ID).write_text(original, encoding="utf-8")
        with Keymap(compile_map(BASE_ID, root)) as base, Keymap(compile_map(REFERENCES[reference])) as ref:
            symbols, types, tables = generate(original, base, ref, layers, overrides)
        files = {"symbols/" + PROBE_ID: symbols, "types/" + PROBE_ID: types,
                 "rules/evdev.post": rules_text()}
        for name, content in files.items():
            (root / name).write_text(content, encoding="utf-8")
        with Keymap(compile_map(PROBE_ID, root)) as generated:
            verify(generated, tables)
        with Keymap(compile_map("es," + PROBE_ID + ",de", root)) as generated:
            verify(generated, tables, group=1)
    return files, tables


def create_probe(original, output, reference="qwerty", layers=LAYERS, overrides=None):
    output = Path(output)
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Choose a new directory: {output}")
    files, tables = prepare_probe(original, reference, layers, overrides)
    output.mkdir(parents=True, exist_ok=False)
    for name, content in files.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return len(tables)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reference", choices=REFERENCES, default="qwerty")
    parser.add_argument("--layers", nargs="+", choices=LAYERS, default=list(LAYERS))
    parser.add_argument("--overrides", type=Path, help="JSON layer -> physical key -> [normal, shifted] or null")
    args = parser.parse_args()
    try:
        overrides = json.loads(args.overrides.read_text()) if args.overrides else {}
        count = create_probe(args.source.read_text(encoding="utf-8"), args.output,
                             args.reference, args.layers, overrides)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.exit(2, f"{exc}\n")
    print(f"Generated and verified {count} keys: {args.output}")
    print(f"Layout: {PROBE_ID}; reference: {args.reference}")
    print("No files installed. Live compositor/application testing is still required.")


if __name__ == "__main__":
    main()
