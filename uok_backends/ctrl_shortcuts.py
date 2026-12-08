#!/usr/bin/env python3
"""Generate a disposable XKB probe for physical Ctrl+Z/X/C/V.

No installation, no keyd, no modifications to the original profile.
"""
import argparse
import itertools
import re
from pathlib import Path

PROBE_ID = "uok_ctrl_probe"
TYPE_FILE = PROBE_ID
TARGETS = {"AB01": ("z", "Z"), "AB02": ("x", "X"),
           "AB03": ("c", "C"), "AB04": ("v", "V")}
TYPE_NAMES = {False: "UOK_PROBE_CTRL_PLAIN", True: "UOK_PROBE_CTRL_ALPHA"}
KEY_RE = re.compile(r"key\s+<([A-Z0-9]+)>\s*\{\s*\[\s*([^\]]+)\]\s*\}\s*;")
SYMBOL_RE = re.compile(r"[A-Za-z0-9_]+")


def type_definition(alpha):
    lines = [f'    type "{TYPE_NAMES[alpha]}" {{',
             "        modifiers = Shift+Lock+Control+LevelThree;"]
    modifiers = ("Shift", "Lock", "Control", "LevelThree")
    for shift, lock, control, level3 in itertools.product((False, True), repeat=4):
        active = [mod for mod, state in zip(modifiers, (shift, lock, control, level3)) if state]
        mask = "+".join(active) or "None"
        if level3:
            level = 4 if shift else 3
        elif control:
            level = 6 if shift else 5
        else:
            level = 2 if shift ^ (lock and alpha) else 1
        lines.append(f"        map[{mask}] = Level{level};")
        if control:
            keep = "Control+Shift" if shift and not level3 else "Control"
            lines.append(f"        preserve[{mask}] = {keep};")
    lines.append("    };")
    return "\n".join(lines)


def types_text():
    return ('default partial xkb_types "basic" {\n'
            '    virtual_modifiers LevelThree;\n'
            + "\n".join(type_definition(alpha) for alpha in (False, True)) + "\n};\n")


def symbols_text(original):
    """Support the explicit four-level key declarations in this profile."""
    if len(re.findall(r'\bxkb_symbols\s+"[^"]+"\s*\{', original)) != 1:
        raise ValueError("Expected exactly one xkb_symbols section")
    counts = dict.fromkeys(TARGETS, 0)

    def replace(match):
        key = match.group(1)
        if key not in TARGETS:
            return match.group(0)
        counts[key] += 1
        levels = [value.strip() for value in match.group(2).split(",")]
        if len(levels) != 4 or not all(SYMBOL_RE.fullmatch(value) for value in levels):
            raise ValueError(f"{key}: expected four explicit keysyms")
        alpha = (len(levels[0]) == 1 and levels[0].isalpha()
                 and levels[1] == levels[0].upper())
        symbols = ", ".join(levels + list(TARGETS[key]))
        return (f'key <{key}> {{ type[Group1] = "{TYPE_NAMES[alpha]}", '
                f'symbols[Group1] = [ {symbols} ] }};')

    pieces = re.split(r"(//[^\n]*|/\*[\s\S]*?\*/)", original)
    output = "".join(piece if i % 2 else KEY_RE.sub(replace, piece)
                     for i, piece in enumerate(pieces))
    if any(count != 1 for count in counts.values()):
        raise ValueError(f"Expected one declaration of each target key: {counts}")
    return output


def rules_text():
    return ("// UOK experimental Ctrl shortcut types\n"
            "! layout = types\n" + PROBE_ID + " = +" + TYPE_FILE + "(basic)\n"
            + "".join(f"! layout[{i}] = types\n{PROBE_ID} = +{TYPE_FILE}(basic)\n"
                      for i in range(1, 5)))


def create_probe(original, output):
    output = Path(output)
    if output.exists():
        raise FileExistsError(f"Choose a new directory: {output}")
    symbols = symbols_text(original)
    files = {"symbols/" + PROBE_ID: symbols, "types/" + TYPE_FILE: types_text(),
             "rules/evdev.post": rules_text()}
    output.mkdir(parents=True, exist_ok=False)
    for name, content in files.items():
        path = output / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        root = create_probe(args.source.read_text(encoding="utf-8"), args.output)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{exc}\n")
    print(f"Generated probe: {root}")
    print(f"Layout: {PROBE_ID}")
    print("No files installed; compile with xkbcli using this include directory.")


if __name__ == "__main__":
    main()
