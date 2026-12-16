"""Compile manual remaps into the limited GNOME state-probe group budget.

This is not a general shortcut executor. Unsupported actions fail closed.
"""
import re
import hashlib
import json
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


def build(original, data, verify=True, *, sid=SID, variant_prefix="uok_shortcuts"):
    if not re.fullmatch(r"uok_[a-z0-9_]{1,100}", sid) or not re.fullmatch(r"[a-z0-9_]+", variant_prefix):
        raise ValueError("Invalid shortcut symbols identifier")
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
            layout, variant = sid, f"{variant_prefix}_{index}"
            if ref == "original":
                include = sid + "(" + sections[0] + ")"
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
        verify_map(compiled, config, manifest, sid=sid)
    return compiled, manifest, config


def verify_map(symbols, config, manifest, *, sid=SID):
    with tempfile.TemporaryDirectory(prefix="uok-manual-") as directory:
        root = Path(directory)
        (root / "symbols").mkdir()
        (root / "symbols" / sid).write_text(symbols, encoding="utf-8")
        groups = [{"layout": sid, "variant": ""}] + manifest["groups"]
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


# Only generated user publications carry this header. Original symbols stay
# untouched; the plan and the compiled symbols share the registry checksum.
PLAN_HEADER = "// UOK shortcut plan v1 "


def plan_token(original, config, sid):
    encoded = json.dumps(model.normalize(config), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256((sid + "\0" + encoded + "\0" + original).encode("utf-8")).hexdigest()


def build_publication(original, data, sid, verify=True):
    token = plan_token(original, data, sid)
    # A changed configuration gets distinct variant names, so Shell cannot
    # reuse a keymap description from the previous generated variants.
    symbols, manifest, _ = build(original, data, verify, sid=sid,
                                 variant_prefix="uok_sc_" + token[:16])
    plan = {"source": sid, "token": token, **manifest}
    return PLAN_HEADER + json.dumps(plan, separators=(",", ":")) + "\n" + symbols


def read_publication_plan(data):
    first = data.split("\n", 1)[0]
    if not first.startswith(PLAN_HEADER):
        return None
    return json.loads(first[len(PLAN_HEADER):])
