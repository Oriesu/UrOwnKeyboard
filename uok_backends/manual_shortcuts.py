"""Compile manual remaps into the limited GNOME state-probe group budget.

This is not a general shortcut executor. Unsupported actions fail closed.
"""
import re
import subprocess
import tempfile
from pathlib import Path

from . import shortcut_model as model, shortcut_layers as xkb

SID = "uok_state_probe"
NATIVE = {"qwerty": ("us", "altgr-intl"), "qwertz": ("de", ""), "azerty": ("fr", "")}
PRIMARY = {"ctrl", "alt", "super"}


def plan(data):
    config = model.normalize(data)
    bindings = {}
    for entry in config["bindings"]:
        trigger, action = entry["trigger"], entry["action"]
        mods = trigger["modifiers"]
        if (action["type"] != "remap" or action["modifiers"] != mods
                or not PRIMARY.intersection(mods) or "altgr" in mods
                or trigger["key"] not in xkb.PHYSICAL
                or not re.fullmatch(r"[a-zA-Z]", action["key"])):
            raise ValueError("State backend currently supports letter remaps with unchanged Ctrl/Alt/Super modifiers, optional Shift, and no AltGr")
        # A group exposes the target letter at its ordinary and Shift levels.
        bindings.setdefault(tuple(mods), {})[trigger["key"]] = action["key"].lower()
    groups, state_map = [], {}
    for mods in model.states():
        key = model.state_key(mods)
        if "altgr" in mods or not PRIMARY.intersection(mods):
            state_map[key] = 0
            continue
        overrides = tuple(sorted(bindings.get(tuple(mods), {}).items()))
        ref = config["reference"]
        if ref == "original" and not overrides:
            state_map[key] = 0
            continue
        signature = (ref, overrides)
        if signature not in groups:
            groups.append(signature)
        state_map[key] = groups.index(signature) + 1
    # GNOME appends its locale fallback; base + at most two shortcut groups.
    if len(groups) > 2:
        raise ValueError("This GNOME backend needs more than two distinct shortcut groups; configuration cannot be represented safely")
    return config, groups, state_map


def build(original, data, verify=True):
    config, groups, states = plan(data)
    sections = re.findall(r'\bxkb_symbols\s+"([^"]+)"\s*\{', original)
    if len(sections) != 1:
        raise ValueError("State probe requires a single original symbols section")
    if not re.fullmatch(r"[A-Za-z0-9_]+", sections[0]):
        raise ValueError("Invalid original section name")
    compiled = original.rstrip() + "\n"
    descriptions = []
    for index, (ref, overrides) in enumerate(groups, 1):
        if ref != "original" and not overrides:
            layout, variant = NATIVE[ref]
        else:
            layout, variant = SID, f"uok_shortcuts_{index}"
            if ref == "original":
                include = SID + "(" + sections[0] + ")"
            else:
                native, native_variant = NATIVE[ref]
                include = native + "(" + (native_variant or "basic") + ")"
            lines = [f'partial alphanumeric_keys xkb_symbols "{variant}" {{',
                     f'    include "{include}"']
            for key, letter in overrides:
                lines.append(f'    replace key <{key}> {{ type[Group1] = "ALPHABETIC", '
                             f'symbols[Group1] = [ {letter}, {letter.upper()} ] }};')
            lines.append("};")
            compiled += "\n".join(lines) + "\n"
        descriptions.append({"layout": layout, "variant": variant})
    manifest = {"groups": descriptions, "states": states}
    if verify:
        verify_map(compiled, config, manifest)
    return compiled, manifest, config


def verify_map(symbols, config, manifest):
    with tempfile.TemporaryDirectory(prefix="uok-manual-") as directory:
        root = Path(directory)
        (root / "symbols").mkdir()
        (root / "symbols" / SID).write_text(symbols, encoding="utf-8")
        groups = [{"layout": SID, "variant": ""}] + manifest["groups"]
        # Include the fourth group when available to model Shell's fallback.
        groups.append({"layout": "es", "variant": ""})
        result = subprocess.run(
            ["xkbcli", "compile-keymap", "--include", str(root), "--include-defaults",
             "--rules", "evdev", "--layout", ",".join(g["layout"] for g in groups),
             "--variant", ",".join(g["variant"] for g in groups)],
            capture_output=True, timeout=30)
        if result.returncode:
            raise ValueError("Manual shortcut keymap failed: " + result.stderr.decode(errors="replace")[:2000])
        with xkb.Keymap(result.stdout) as km:
            for entry in config["bindings"]:
                trigger = entry["trigger"]
                mods = trigger["modifiers"]
                group = manifest["states"][model.state_key(mods)]
                state = ("shift" in mods, False, "ctrl" in mods, "alt" in mods,
                         "super" in mods, False)
                symbol, preserved = km.sample(trigger["key"], state, group)
                expected = entry["action"]["key"].lower()
                if "shift" in mods:
                    expected = expected.upper()
                required = {name for mod, name in (("ctrl", "Control"), ("alt", "Alt"),
                                                    ("super", "Super")) if mod in mods}
                if symbol != expected or not required.issubset(preserved):
                    raise ValueError(f"{trigger}: compiled shortcut differs ({symbol}, {preserved})")
