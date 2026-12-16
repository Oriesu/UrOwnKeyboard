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
        # Keep a conventional alphabetic group for Ctrl shortcuts. Some
        # clients look up the key again with Control removed. The other
        # states share a conditional variant of the reference.
        if ref != "qwerty" or any(k not in LETTERS for row in bindings.values() for k in row):
            raise ValueError("Más de dos grupos. El grupo compartido requiere letras de la referencia QWERTY.")
        preferred = bindings.get(("ctrl",)) or bindings.get(("ctrl", "shift"))
        if preferred:
            keys = sorted({k for row in bindings.values() if row != preferred for k in row})
            groups = [(ref, tuple((k, None) for k in keys)),
                      (ref, tuple(sorted(preferred.items())))]
        else:
            keys = sorted({k for row in bindings.values() for k in row})
            groups = [(ref, ()), (ref, tuple((k, None) for k in keys))]
        for mods in model.states():
            key = model.state_key(mods)
            if state_map[key]:
                row = bindings.get(tuple(mods))
                dedicated = row == preferred if preferred else bool(row)
                state_map[key] = 2 if dedicated else 1
    return config, groups, state_map


LETTERS = {f"{row}{i:02}": letter for row, letters in (
    ("AD", "qwertyuiop"), ("AC", "asdfghjkl"), ("AB", "zxcvbnm"))
    for i, letter in enumerate(letters, 1)}


def shared_keys(groups):
    return [key for _, pairs in groups for key, letter in pairs if letter is None]


def shared_rules(ids):
    # Limit type definitions to multi-layout maps starting with this profile.
    return ("! layout[1] = types\n" +
            "".join(f"  {sid} = +{sid}(basic)\n" for sid in sorted(ids))).encode()


def conditional(config, keys, sid):
    overrides = {(tuple(e["trigger"]["modifiers"]), e["trigger"]["key"]):
                 e["action"]["key"].lower() for e in config["bindings"]}
    declarations = {}
    types = ['default partial xkb_types "basic" {']
    for key in keys:
        table = {}
        for state in xkb.STATES:
            shift, lock, ctrl, alt, super_, altgr = state
            mods = tuple(m for m, on in zip(model.MODIFIERS, (ctrl, alt, super_, shift, altgr)) if on)
            letter = overrides.get((mods, key), LETTERS[key])
            preserved = tuple(m for m, on in zip(xkb.MODS[2:5], state[2:5]) if on)
            table[state] = (letter.upper() if shift != lock else letter, preserved)
        declarations[key], definition = xkb.emit_key(
            key, table, real_mods=True, prefix="UOK_SC_" + hashlib.sha256(sid.encode()).hexdigest()[:16] + "_")
        types.append(definition)
    return declarations, ("\n".join(types) + "\n};\n").encode()


def publication_types(config, sid):
    if not config:
        return None
    data, groups, _ = plan(config)
    keys = shared_keys(groups)
    return conditional(data, keys, sid)[1] if keys else None


def build(original, data, verify=True, *, sid=SID, variant_prefix="uok_shortcuts"):
    if not re.fullmatch(r"uok_[a-z0-9_]{1,100}", sid) or not re.fullmatch(r"[a-z0-9_]+", variant_prefix):
        raise ValueError("Invalid shortcut symbols identifier")
    config, groups, states = plan(data)
    sections = re.findall(r'\bxkb_symbols\s+"([^"]+)"\s*\{', original)
    if len(sections) != 1:
        raise ValueError("State probe requires a single original symbols section")
    if not re.fullmatch(r"[A-Za-z0-9_]+", sections[0]):
        raise ValueError("Invalid original section name")
    keys = shared_keys(groups)
    if keys and sid == SID:
        raise ValueError("Usa un perfil normal para los grupos compartidos")
    declarations = conditional(config, keys, sid)[0] if keys else {}
    compiled = original.rstrip() + "\n"
    descriptions = []
    for index, (ref, overrides) in enumerate(groups, 1):
        if ref in NATIVE and not overrides:
            layout, variant = NATIVE[ref]
        else:
            layout, variant = sid, f"{variant_prefix}_{index}"
            if ref == "original":
                include = sid + "(" + sections[0] + ")"
            else:
                include = model.references.include(ref)
            lines = [f'partial alphanumeric_keys xkb_symbols "{variant}" {{',
                     f'    include "{include}"']
            for key, letter in overrides:
                if letter is None:
                    lines.append("    " + declarations[key])
                    continue
                lines.append(f'    replace key <{key}> {{ type[Group1] = "ALPHABETIC", '
                             f'symbols[Group1] = [ {letter}, {letter.upper()} ] }};')
            lines.append("};")
            compiled += "\n".join(lines) + "\n"
        descriptions.append({"layout": layout, "variant": variant})
    manifest = {"groups": descriptions, "states": states}
    if verify:
        verify_map(compiled, config, manifest, sid=sid)
    return compiled, manifest, config


def verify_map(symbols, config, manifest, *, sid=SID, live=False):
    types = publication_types(config, sid)
    with tempfile.TemporaryDirectory(prefix="uok-manual-") as directory:
        root = Path(directory)
        (root / "symbols").mkdir()
        (root / "symbols" / sid).write_text(symbols, encoding="utf-8")
        if types and not live:
            (root / "types").mkdir()
            (root / "types" / sid).write_bytes(types)
            (root / "rules").mkdir()
            (root / "rules/evdev.post").write_bytes(shared_rules([sid]))
        includes = [] if live else ["--include", str(root), "--include-defaults"]
        groups = [{"layout": sid, "variant": ""}] + manifest["groups"]
        # Include the fourth group when available to model Shell's fallback.
        groups.append({"layout": "es", "variant": ""})
        result = subprocess.run(
            ["xkbcli", "compile-keymap", *includes,
             "--rules", "evdev", "--layout", ",".join(g["layout"] for g in groups),
             "--variant", ",".join(g["variant"] for g in groups)],
            capture_output=True, timeout=30)
        if result.returncode:
            raise ValueError("Manual shortcut keymap failed: " + result.stderr.decode(errors="replace")[:2000])
        with xkb.Keymap(result.stdout) as km:
            if types:
                verify_shared(km, config, manifest)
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


def verify_shared(km, config, manifest):
    expected = {(model.state_key(e["trigger"]["modifiers"]), e["trigger"]["key"]):
                e["action"]["key"].lower() for e in config["bindings"]}
    keys = {k for _, k in expected}
    preferred = "ctrl" if any(mask == "ctrl" for mask, _ in expected) else "ctrl+shift"
    for (mask, key), letter in expected.items():
        if mask == preferred:
            group = manifest["states"][mask]
            for shift in (False, True):
                plain = (shift, False, False, False, False, False)
                if km.sample(key, plain, group)[0] != (letter.upper() if shift else letter):
                    raise ValueError(f"{mask} {key}: el atajo pierde su letra al retirar Ctrl")
    for state in xkb.STATES:
        shift, lock, ctrl, alt, super_, altgr = state
        mask = model.state_key([m for m, on in zip(
            model.MODIFIERS, (ctrl, alt, super_, shift, altgr)) if on])
        group = manifest["states"][mask]
        if altgr or not (ctrl or alt or super_):
            if group:
                raise ValueError("El grupo compartido afecta a la escritura o AltGr")
            continue
        for key in keys:
            letter = expected.get((mask, key), LETTERS[key])
            symbol = letter.upper() if shift != lock else letter
            preserved = tuple(m for m, on in zip(xkb.MODS[2:5], state[2:5]) if on)
            if km.sample(key, state, group) != (symbol, preserved):
                raise ValueError(f"{mask} {key}: el grupo compartido altera el símbolo o los modificadores")


# Only generated user publications carry this header. Original symbols stay
# untouched; the plan and the compiled symbols share the registry checksum.
PLAN_HEADER = "// UOK shortcut plan v1 "


def plan_token(original, config, sid):
    encoded = json.dumps(model.normalize(config), sort_keys=True, separators=(",", ":"))
    # Invalidate the previous conditional-only variants even when the user
    # has not edited their bindings. Leave all unaffected tokens intact.
    _, groups, _ = plan(config)
    if shared_keys(groups[:1]):
        encoded = "ctrl-base-v2:" + encoded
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
