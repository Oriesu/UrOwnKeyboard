"""Compile manual remaps into the limited GNOME state-probe group budget.

This is not a general shortcut executor. Unsupported actions fail closed.
"""
import re
import ctypes as C
import ctypes.util
from functools import lru_cache
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from . import shortcut_model as model, shortcut_layers as xkb, physical_keys, keypad_types

SID = "uok_state_probe"
NATIVE = {"qwerty": ("us", "altgr-intl"), "qwertz": ("de", ""), "azerty": ("fr", "")}
PRIMARY = {"ctrl", "alt", "super"}
# Num Lock must remain a lock trigger. The remaining keypad positions can
# be assigned in dedicated groups without changing the existing lock state.
KEYPAD_TRIGGERS = physical_keys.KEYPAD_CODES - {"NMLK"}


@lru_cache(maxsize=1)
def _keysym_library():
    name = ctypes.util.find_library("xkbcommon")
    if not name:
        raise ValueError("libxkbcommon is required")
    lib = C.CDLL(name)
    for symbol, args, restype in (
        ("xkb_keysym_from_name", [C.c_char_p, C.c_int], C.c_uint),
        ("xkb_keysym_get_name", [C.c_uint, C.c_char_p, C.c_size_t], C.c_int),
        ("xkb_keysym_to_utf32", [C.c_uint], C.c_uint),
        ("xkb_utf32_to_keysym", [C.c_uint], C.c_uint),
        ("xkb_keysym_to_lower", [C.c_uint], C.c_uint),
        ("xkb_keysym_to_upper", [C.c_uint], C.c_uint),
    ):
        fn = getattr(lib, symbol)
        fn.argtypes, fn.restype = args, restype
    return lib


def target_character(symbol):
    lib = _keysym_library()
    sym = lib.xkb_keysym_from_name(symbol.encode(), 0)
    value = lib.xkb_keysym_to_utf32(sym)
    return chr(value) if value and chr(value).isprintable() else None


@lru_cache(maxsize=512)
def target_pair(value):
    """Printable logical keysym; case pairs retain conventional XKB levels.

    A nonalphabetic destination is explicit (e.g. Shift+1 is not "!").
    Use the keysym exclam when that is the intended destination.
    """
    lib = _keysym_library()
    if len(value) == 1:
        sym = lib.xkb_utf32_to_keysym(ord(value))
    elif model.SYMBOL.fullmatch(value):
        sym = lib.xkb_keysym_from_name(value.encode(), 0)
    else:
        sym = 0
    code = lib.xkb_keysym_to_utf32(sym)
    if not code or not chr(code).isprintable() or chr(code).isspace():
        raise ValueError("El destino debe ser una letra, número o signo XKB imprimible")
    def name(keysym):
        buf = C.create_string_buffer(128)
        if lib.xkb_keysym_get_name(keysym, buf, len(buf)) <= 0:
            raise ValueError("Unknown keysym")
        return buf.value.decode()
    return name(lib.xkb_keysym_to_lower(sym)), name(lib.xkb_keysym_to_upper(sym))


def target_key(value):
    return target_pair(value)[0]


def target_symbol(value, shift, lock=False):
    low, high = target_pair(value)
    return high if shift != lock else low


def target_sample(value, state):
    shift, lock, *_ = state
    low, high = target_pair(value)
    preserved = tuple(m for m, on in zip(xkb.MODS[2:5], state[2:5]) if on)
    # ALPHABETIC consumes Lock; TWO_LEVEL does not.
    if low == high and lock:
        preserved = ("Lock",) + preserved
    return target_symbol(value, shift, lock), preserved


def plan(data):
    config = model.normalize(data)
    bindings = {}
    for entry in config["bindings"]:
        trigger, action = entry["trigger"], entry["action"]
        mods = trigger["modifiers"]
        if (action["type"] != "remap" or action["modifiers"] != mods
                or not PRIMARY.intersection(mods) or "altgr" in mods
                or trigger["key"] not in (physical_keys.supported_positions() | KEYPAD_TRIGGERS)):
            raise ValueError("State backend currently supports printable remaps with unchanged Ctrl/Alt/Super modifiers, optional Shift, and no AltGr")
        # A group exposes the target symbol at its ordinary and Shift levels.
        bindings.setdefault(tuple(mods), {})[trigger["key"]] = target_key(action["key"])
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
        if ref == "original":
            raise ValueError("Más de dos grupos: selecciona una referencia XKB externa para compartir grupos.")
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
    if any(key in KEYPAD_TRIGGERS for key in shared_keys(groups)):
        raise ValueError("Los atajos del teclado numérico requieren un grupo dedicado para conservar NumLock.")
    return config, groups, state_map


def shared_keys(groups):
    return [key for _, pairs in groups for key, letter in pairs if letter is None]


def shared_rules(ids, *, legacy=False, primary_only=False):
    # GNOME may place a layout in any of four positions. Type names are
    # either generated per-profile or fixed portable keypad definitions.
    # Loading a type does not change any key in the other layouts.
    pairs = "".join(f"  {sid} = +{sid}(basic)\n" for sid in sorted(ids))
    sections = [] if legacy else ["! layout = types\n" + pairs]
    for index in range(1, 2 if legacy or primary_only else 5):
        sections.append(f"! layout[{index}] = types\n" + pairs)
    return "".join(sections).encode()


def original_fallbacks(config, groups, original):
    """Read the actual original map for absent positions with shared overrides."""
    ref = config["reference"]
    if ref == "original":
        return {}
    keys = set(shared_keys(groups)) & model.references.missing_positions(ref)
    if not keys:
        return {}
    if original is None:
        raise ValueError("El mapa original es necesario para conservar posiciones ausentes de la referencia.")
    from . import layout_preview
    with tempfile.TemporaryDirectory(prefix="uok-reference-base-") as directory:
        path = Path(directory) / "original"
        path.write_text(original, encoding="utf-8")
        text = layout_preview.compile_layout("original", original=path)
        with xkb.Keymap(text.encode()) as km:
            return {(key, state): km.sample(key, state) for key in keys for state in xkb.STATES}


def reference_sample(ref, key, state, fallback):
    if key in model.references.missing_positions(ref):
        return fallback(key, state)
    return model.references.samples(ref, state)[key]


def conditional(config, keys, sid, base):
    overrides = {(tuple(e["trigger"]["modifiers"]), e["trigger"]["key"]):
                 target_key(e["action"]["key"]) for e in config["bindings"]}
    declarations = {}
    types = ['default partial xkb_types "basic" {']
    for key in keys:
        table = {}
        for state in xkb.STATES:
            shift, lock, ctrl, alt, super_, altgr = state
            mods = tuple(m for m, on in zip(model.MODIFIERS, (ctrl, alt, super_, shift, altgr)) if on)
            target = overrides.get((mods, key))
            if target is not None:
                table[state] = target_sample(target, state)
            else:
                table[state] = reference_sample(config["reference"], key, state[:-1] + (False,),
                                                lambda k, s: base[(k, s)])

        declarations[key], definition = xkb.emit_key(
            key, table, real_mods=True, prefix="UOK_SC_" + hashlib.sha256(sid.encode()).hexdigest()[:16] + "_")
        types.append(definition)
    return declarations, ("\n".join(types) + "\n};\n").encode()


def isolated_reference_groups(config, groups, sid, base):
    """Keep the original modifier topology for references with nonstandard CAPS.

    Including Neo/Colemak verbatim can change the physical Caps key or
    modifier_map across groups. Generate only alphabetic positions, using
    the logical reference samples and the original profile for other keys.
    """
    if not groups or config["reference"] == "original" or not model.references.nonstandard_caps(config["reference"]):
        return None
    overrides = {(tuple(e["trigger"]["modifiers"]), e["trigger"]["key"]):
                 target_key(e["action"]["key"]) for e in config["bindings"]}
    declarations = {}
    types = ['default partial xkb_types "basic" {']
    prefix = "UOK_ISO_" + hashlib.sha256(sid.encode()).hexdigest()[:16] + "_"
    for index, (ref, pairs) in enumerate(groups, 1):
        row = dict(pairs)
        declarations[index] = {}
        for key in sorted(physical_keys.supported_positions()):
            if key in model.references.missing_positions(ref) and key not in row:
                # The variant includes the original source; inherit its type
                # and symbols rather than replacing an absent key by NoSymbol.
                continue
            table = {}
            for state in xkb.STATES:
                shift, lock, ctrl, alt, super_, altgr = state
                mods = tuple(m for m, on in zip(model.MODIFIERS, (ctrl, alt, super_, shift, altgr)) if on)
                target = row.get(key)
                if key in row and target is None:
                    target = overrides.get((mods, key))
                table[state] = (target_sample(target, state) if target is not None
                                else reference_sample(ref, key, state[:-1] + (False,),
                                                      lambda k, s: base[(k, s)]))
                # AltGr never activates these groups; use a valid ordinary
                # reference state instead of introducing additional levels.
            declaration, definition = xkb.emit_key(
                key, table, real_mods=True, prefix=prefix + str(index) + "_")
            declarations[index][key] = declaration
            types.append(definition)
    return declarations, ("\n".join(types) + "\n};\n").encode()


def _shortcut_types(config, sid, original=None):
    if not config:
        return None
    data, groups, _ = plan(config)
    base = original_fallbacks(data, groups, original)
    isolated = isolated_reference_groups(data, groups, sid, base)
    if isolated:
        return isolated[1]
    keys = shared_keys(groups)
    return conditional(data, keys, sid, base)[1] if keys else None


def publication_types(config, sid, original=None):
    return keypad_types.merge(original, _shortcut_types(config, sid, original))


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
    base = original_fallbacks(config, groups, original)
    isolated = isolated_reference_groups(config, groups, sid, base)
    declarations = conditional(config, keys, sid, base)[0] if keys and not isolated else {}
    compiled = original.rstrip() + "\n"
    descriptions = []
    for index, (ref, overrides) in enumerate(groups, 1):
        if ref in NATIVE and not overrides and not isolated:
            layout, variant = NATIVE[ref]
        else:
            layout, variant = sid, f"{variant_prefix}_{index}"
            if ref == "original" or isolated:
                include = sid + "(" + sections[0] + ")"
            else:
                include = model.references.include(ref)
            lines = [f'partial alphanumeric_keys xkb_symbols "{variant}" {{',
                     f'    include "{include}"']
            if isolated:
                lines.extend("    " + declaration for declaration in isolated[0][index].values())
            for key, letter in ([(k, v) for k, v in overrides if k in KEYPAD_TRIGGERS]
                                if isolated else overrides):
                if letter is None:
                    lines.append("    " + declarations[key])
                    continue
                low, high = target_pair(letter)
                kind = "ALPHABETIC" if low != high else "TWO_LEVEL"
                lines.append(f'    replace key <{key}> {{ type[Group1] = "{kind}", '
                             f'symbols[Group1] = [ {low}, {high} ] }};')
            lines.append("};")
            compiled += "\n".join(lines) + "\n"
        descriptions.append({"layout": layout, "variant": variant})
    manifest = {"groups": descriptions, "states": states}
    if verify:
        verify_map(compiled, config, manifest, sid=sid)
    return compiled, manifest, config


def verify_map(symbols, config, manifest, *, sid=SID, live=False):
    shortcut_types = _shortcut_types(config, sid, symbols)
    types = keypad_types.merge(symbols, shortcut_types)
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
        # Compile the same default source alone through the normal rules.
        # Group 0 in a multi-group map can change because an additional
        # layout modifies global modifier mappings or shared key types.
        base = subprocess.run(
            ["xkbcli", "compile-keymap", *includes, "--rules", "evdev", "--layout", sid],
            capture_output=True, timeout=30)
        if base.returncode:
            raise ValueError("Original keymap failed: " + base.stderr.decode(errors="replace")[:2000])
        if keypad_types.types_for(symbols):
            keypad_types.verify_compiled(symbols, base.stdout)
        with xkb.Keymap(result.stdout) as km, xkb.Keymap(base.stdout) as original:
            verify_original(km, original)
            if shortcut_types:
                verify_shared(km, config, manifest)
            if config["reference"] != "original":
                verify_reference(km, config, manifest)
            verify_keypad(km, config, manifest)
            for entry in config["bindings"]:
                trigger = entry["trigger"]
                mods = trigger["modifiers"]
                group = manifest["states"][model.state_key(mods)]
                state = ("shift" in mods, False, "ctrl" in mods, "alt" in mods,
                         "super" in mods, False)
                symbol, preserved = km.sample(trigger["key"], state, group)
                expected = target_symbol(entry["action"]["key"], "shift" in mods)
                required = {name for mod, name in (("ctrl", "Control"), ("alt", "Alt"),
                                                    ("super", "Super")) if mod in mods}
                if symbol != expected or not required.issubset(preserved):
                    raise ValueError(f"{trigger}: compiled shortcut differs ({symbol}, {preserved})")


def verify_original(km, original):
    """Ensure normal/AltGr typing and keys outside the remappable block survive.

    Validate group zero in every modifier state, including keypad and
    function positions. A reference group may intentionally have different
    keypad symbols (e.g. decimal separator); only group zero must match the
    original. Num Lock is simulated independently, never in the session.
    """
    defined = set(original.keycodes().values())
    alpha = physical_keys.supported_positions() & defined
    keypad = physical_keys.KEYPAD_CODES & defined
    functions = {key for key in defined if physical_keys.is_function(key)}
    special = keypad | functions
    for state in xkb.STATES:
        shift, lock, ctrl, alt, super_, altgr = state
        mask = model.state_key([m for m, on in zip(
            model.MODIFIERS, (ctrl, alt, super_, shift, altgr)) if on])
        for key in sorted(alpha | special):
            for num in (False, True) if key in keypad else (False,):
                expected = original.sample(key, state, numlock=num)
                actual = km.sample(key, state, 0, numlock=num)
                if actual != expected:
                    raise ValueError(
                        f"Mapa original, {key}, estado {mask or 'normal'}, "
                        f"Caps Lock={lock}, Num Lock={num}: "
                        f"esperado {expected}, obtenido {actual}. La publicación no es segura.")


def verify_shared(km, config, manifest):
    expected = {(model.state_key(e["trigger"]["modifiers"]), e["trigger"]["key"]):
                target_key(e["action"]["key"]) for e in config["bindings"]}
    keys = {k for _, k in expected} - KEYPAD_TRIGGERS
    preferred = "ctrl" if any(mask == "ctrl" for mask, _ in expected) else "ctrl+shift"
    for (mask, key), letter in expected.items():
        if mask == preferred and key not in KEYPAD_TRIGGERS:
            group = manifest["states"][mask]
            for shift in (False, True):
                plain = (shift, False, False, False, False, False)
                if km.sample(key, plain, group)[0] != target_symbol(letter, shift):
                    raise ValueError(f"{mask} {key}: el atajo pierde su símbolo al retirar Ctrl")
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
            target = expected.get((mask, key))
            sample = (target_sample(target, state) if target is not None else
                      reference_sample(config["reference"], key, state, lambda k, s: km.sample(k, s, 0)))
            actual = km.sample(key, state, group)
            if actual != sample:
                lock_note = " + Caps Lock" if lock else ""
                raise ValueError(
                    f"Referencia {config['reference']}, {mask}{lock_note}, tecla {key}: "
                    f"el grupo compartido altera el símbolo o los modificadores "
                    f"(esperado {sample}, obtenido {actual}). La publicación no es segura.")


def verify_keypad(km, config, manifest):
    """Check remapped keypad keys in every state, with NumLock on and off.

    Require dedicated groups and reject accidental remaps on any other
    layer. Never change the physical NumLock key or group zero.
    """
    expected = {(model.state_key(e["trigger"]["modifiers"]), e["trigger"]["key"]):
                e["action"]["key"] for e in config["bindings"]
                if e["trigger"]["key"] in KEYPAD_TRIGGERS}
    keys = {key for _, key in expected}
    if not keys:
        return
    for (mask, key), target in expected.items():
        if mask in ("ctrl", "ctrl+shift"):
            group = manifest["states"][mask]
            for shift in (False, True):
                for num in (False, True):
                    plain = (shift, False, False, False, False, False)
                    if km.sample(key, plain, group, numlock=num)[0] != target_symbol(target, shift):
                        raise ValueError(f"{mask} {key}: el atajo pierde su símbolo al retirar Ctrl")
    for state in xkb.STATES:
        shift, lock, ctrl, alt, super_, altgr = state
        mask = model.state_key([m for m, on in zip(
            model.MODIFIERS, (ctrl, alt, super_, shift, altgr)) if on])
        group = manifest["states"][mask]
        for key in keys:
            for num in (False, True):
                target = expected.get((mask, key))
                wanted = (target_sample(target, state) if target is not None
                          else km.sample(key, state, 0, numlock=num))
                actual = km.sample(key, state, group, numlock=num)
                if actual != wanted:
                    raise ValueError(f"{key}, {mask or 'normal'}, Caps Lock={lock}, NumLock={num}: "
                                     f"esperado {wanted}, obtenido {actual}. La publicación no es segura.")


def verify_reference(km, config, manifest):
    """Validate every unmodified alphanumeric key in all active reference states."""
    if config["reference"] == "original":
        return
    overridden = {(model.state_key(e["trigger"]["modifiers"]), e["trigger"]["key"])
                  for e in config["bindings"]}
    for state in xkb.STATES:
        shift, lock, ctrl, alt, super_, altgr = state
        mask = model.state_key([m for m, on in zip(
            model.MODIFIERS, (ctrl, alt, super_, shift, altgr)) if on])
        group = manifest["states"][mask]
        if not group:
            continue
        for key in physical_keys.supported_positions():
            if (mask, key) in overridden:
                continue
            expected = reference_sample(config["reference"], key, state, lambda k, s: km.sample(k, s, 0))
            actual = km.sample(key, state, group)
            if actual != expected:
                lock_note = " + Caps Lock" if lock else ""
                raise ValueError(f"Referencia {config['reference']}, {mask}{lock_note}, tecla {key}: "
                                 f"la referencia altera el símbolo o los modificadores "
                                 f"(esperado {expected}, obtenido {actual}). "
                                 "La publicación no es segura.")


# Only generated user publications carry this header. Original symbols stay
# untouched; the plan and the compiled symbols share the registry checksum.
PLAN_HEADER = "// UOK shortcut plan v1 "


def plan_token(original, config, sid):
    encoded = json.dumps(model.normalize(config), sort_keys=True, separators=(",", ":"))
    # Shared types now sample the real reference. Refresh their variant
    # names, leaving unaffected (non-shared) tokens intact.
    _, groups, _ = plan(config)
    if groups and config["reference"] != "original" and model.references.nonstandard_caps(config["reference"]):
        encoded = "reference-isolated-fallback-v5:" + encoded
    elif shared_keys(groups):
        missing = model.references.missing_positions(config["reference"])
        encoded = ("reference-fallback-v4:" if missing.intersection(shared_keys(groups))
                   else "reference-levels-v3:") + encoded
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
