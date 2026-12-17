"""Compile a single layout for display without connecting to an X server."""
import re
import subprocess
import tempfile
from pathlib import Path
from functools import lru_cache
from . import user_xkb, keypad_types

_INCLUDE = re.compile(r"[A-Za-z0-9_-]+(?:\([A-Za-z0-9_-]+\))?")


def compile_layout(include, *, original=None):
    if not isinstance(include, str) or not _INCLUDE.fullmatch(include):
        raise ValueError("Invalid XKB layout identifier")
    # xkbcomp's text output is the resolved keymap, not the active X11 map.
    # Place an explicitly selected profile in a private include root to avoid
    # collisions with system layouts or another profile of the same name.
    with tempfile.TemporaryDirectory(prefix="uok-preview-") as directory:
        root = Path(directory)
        raw = None
        if original is not None:
            (root / "symbols").mkdir()
            raw = Path(original).read_bytes()
            (root / "symbols/uok_preview").write_bytes(raw)
            include = "uok_preview"
        elif include.startswith("uok_") and "(" not in include:
            path = user_xkb.user_root() / "symbols" / include
            raw = user_xkb.read_file(path)
        types = keypad_types.types_for(raw)
        if types:
            (root / "types").mkdir()
            (root / "types/uok_keypad_preview").write_bytes(types)
        type_include = "complete+uok_keypad_preview(basic)" if types else "complete"
        source = ('xkb_keymap { xkb_keycodes { include "evdev+aliases(qwerty)" }; '
                  'xkb_types { include "' + type_include + '" }; xkb_compatibility { include "complete" }; '
                  'xkb_symbols { include "pc+' + include + '+inet(evdev)" }; };')
        paths = [root, user_xkb.user_root(), Path.home() / ".xkb"]
        args = ["xkbcomp", "-w", "0", *["-I" + str(p) for p in paths if p.is_dir()],
                "-xkb", "-", "-"]
        result = subprocess.run(args, input=source, text=True, capture_output=True, timeout=10)
        if result.returncode or not result.stdout.strip():
            raise ValueError("Cannot compile XKB layout for preview: " + result.stderr[:1000])
        if types:
            keypad_types.verify_compiled(raw, result.stdout)
        return result.stdout


def compile_profile(profile, *, published=False):
    if published:
        sid = user_xkb.published_source_id(profile)
        if sid:
            return compile_layout(sid, original=user_xkb.user_root() / "symbols" / sid)
    if not profile.get("xkb_file"):
        raise ValueError("Profile has no XKB symbols file")
    return compile_layout(profile["id"], original=profile["xkb_file"])


def parse_symbols(text):
    """Read resolved Group1 symbols, preserving all XKB levels.

    Do not confuse subsequent action arrays or Group2 with Group1 symbols.
    """
    result = {}
    for code, body in re.findall(r"key\s+<([^>]+)>\s*\{(.*?)\};", text or "", re.S):
        match = re.search(r"symbols\s*\[\s*Group1\s*\]\s*=\s*\[([^\]]*)\]", body)
        if match is None:
            match = re.match(r"\s*\[([^\]]*)\]", body)
        if match:
            values = [value.strip() for value in match.group(1).split(",") if value.strip()]
            if values:
                result[code] = values
    return result


def key_outputs(text, codes, modifiers, *, caps_lock=False, num_lock=False):
    """Inspect actual XKB types in an isolated state, never the live desktop."""
    return dict(_key_outputs(text, tuple(sorted(codes)), tuple(sorted(modifiers)),
                             bool(caps_lock), bool(num_lock)))


def function_outputs(text, codes, modifiers):
    """Compatibility entry point for the earlier function-key preview."""
    return key_outputs(text, codes, modifiers)


@lru_cache(maxsize=32)
def _key_outputs(text, codes, modifiers, caps_lock, num_lock):
    if not text:
        return ()
    from .shortcut_layers import Keymap
    mods = set(modifiers)
    state = ("shift" in mods, caps_lock, "ctrl" in mods, "alt" in mods,
             "super" in mods, "altgr" in mods)
    result = {}
    try:
        with Keymap(text.encode()) as keymap:
            for code in codes:
                try:
                    result[code] = keymap.sample(code, state, logical_lock=True, numlock=num_lock)[0]
                except ValueError:
                    continue
    except (OSError, ValueError):
        pass
    return tuple(result.items())


def shortcut_previews(data, text, key_names, symbols, modifiers, *,
                      caps_lock=False, num_lock=False, drafts=()):
    """Predict displayed symbols, distinguishing the base map from staged rules.

    Modifiers and locks affect only this preview. Locks never become shortcut
    triggers. A draft can be simulated but is not a native XKB assignment.
    """
    from . import bindings as b, physical_keys
    modifiers = tuple(modifiers)
    mods = set(modifiers)
    original = key_outputs(text, key_names.values(), mods, caps_lock=caps_lock, num_lock=num_lock)
    reference = {}
    ref = data["reference"]
    reference_active = (ref != "original" and "altgr" not in mods
                        and bool(mods & {"ctrl", "alt", "super"}))
    if reference_active:
        try:
            # Compile the actual reference types, including Num Lock.
            source = b.model.references.source(ref)
            positions = set(key_names.values()) & physical_keys.supported_positions()
            # Ordinary external groups can carry their own keypad symbols
            # (notably KPDL). Isolated references instead inherit the base.
            if not b.model.references.nonstandard_caps(ref):
                positions |= set(key_names.values()) & physical_keys.KEYPAD_CODES
            reference = key_outputs(source, positions, mods, caps_lock=caps_lock, num_lock=num_lock)
        except (KeyError, OSError, ValueError):
            pass
    result = {}
    for alias, code in key_names.items():
        src = b.chord("+".join(list(modifiers) + [alias]), first=False)
        verified = code in original
        nominal = b.original_level(symbols.get(code, ()), mods)
        base = original.get(code, nominal)
        manual = data["rules"].get(src)
        automatic = b.automatic(data, src) if manual is None else None
        val = manual or automatic
        output, kind = base, "original"
        if manual is not None:
            if src in drafts:
                output = (manual.split("+")[-1] if "+" in manual and "," not in manual else "…")
                kind = "draft"
            else:
                try:
                    output = b.manual_shortcuts.target_symbol(manual.split("+")[-1],
                                    "shift" in mods, caps_lock)
                    kind = "remap"
                except (ValueError, OSError):
                    output, kind = None, "unverified"
        elif reference_active and code in physical_keys.supported_positions():
            if code in reference:
                if code in b.model.references.missing_positions(ref):
                    output, kind = base, "fallback"
                else:
                    output, kind = reference[code], "reference"
            else:
                output = automatic.split("+")[-1] if automatic else None
                kind = "unverified"
        elif reference_active and code in physical_keys.KEYPAD_CODES and code in reference:
            # This is the reference candidate, not a confirmed live group.
            if reference[code] != base:
                output, kind = reference[code], "reference"
        result[alias] = {"source": src, "binding": val, "original": base,
                         "original_verified": verified, "output": output, "kind": kind}
    return result


def compact_symbol(symbol):
    """Readable keycap label; retain the exact keysym in the tooltip."""
    if symbol in (None, "", "NoSymbol", "VoidSymbol"):
        return "—"
    from .manual_shortcuts import target_character
    try:
        printable = target_character(symbol)
    except (OSError, ValueError):
        printable = None
    if printable:
        return printable
    if symbol.startswith("KP_"):
        return {"Prior": "PgUp", "Next": "PgDn", "Decimal": ".", "Separator": ","}.get(
            symbol[3:], symbol[3:])
    return symbol if len(symbol) <= 5 else "…"


def _compile_edit(source):
    with tempfile.TemporaryDirectory(prefix="uok-key-edit-") as directory:
        path = Path(directory) / "probe"
        path.write_text(source, encoding="utf-8")
        return compile_layout("probe", original=path)


def _levels(values):
    return tuple((list(values) + ["NoSymbol"] * 4)[:4])


def verify_special_edit(source, code, wanted, original=(), *, original_map=None):
    """Check physical modifier levels and preserve higher native function levels."""
    text = _compile_edit(source)
    actual = parse_symbols(text).get(code, [])
    if _levels(actual) != _levels(wanted):
        raise ValueError(f"<{code}>: XKB no conserva los niveles solicitados ({', '.join(actual) or 'sin símbolo'}).")
    if tuple(actual[4:]) != tuple(original[4:]):
        raise ValueError(f"<{code}>: la edición alteraría niveles especiales superiores a los cuatro editables.")
    from .shortcut_layers import Keymap
    with Keymap(text.encode()) as keymap:
        for index, value in enumerate(_levels(wanted)):
            if value == "NoSymbol":
                continue
            for num in (False, True):
                state = (bool(index & 1), False, False, False, False, bool(index & 2))
                actual = keymap.sample(code, state, numlock=num)[0]
                if actual != keymap.canonical(value):
                    raise ValueError(f"<{code}>: el nivel {index + 1} no es accesible físicamente ({actual}).")
        if original_map:
            _verify_control_alt(original_map, keymap, code)


def _verify_control_alt(original_map, keymap, code):
    from .shortcut_layers import Keymap
    with Keymap(original_map.encode()) as before:
        for num in (False, True):
            state = (False, False, True, True, False, False)
            previous = before.sample(code, state, numlock=num)
            ordinary = before.sample(code, (False,) * 6, numlock=num)
            # If Ctrl+Alt simply forwarded the ordinary symbol, edits to the
            # ordinary level may change it intentionally. Protect distinct
            # native outputs and types that consume the modifier chord.
            if (previous[0] != ordinary[0] or not {"Control", "Alt"} <= set(previous[1])):
                if previous != keymap.sample(code, state, numlock=num):
                    raise ValueError(f"<{code}>: la edición alteraría el estado nativo Ctrl+Alt.")


# NumLock is a protected lock trigger. The CTRL+ALT operator type has a
# separate fifth native level and does not depend on NumLock.
KEYPAD_OPERATORS = frozenset({"KPAD", "KPSU", "KPDV", "KPMU"})


def _keypad_shift_policy(code, original_map):
    """Derive the two Shift levels and consumed modifiers from the original."""
    from .shortcut_layers import Keymap
    levels = parse_symbols(original_map).get(code, ())
    if len(levels) < 2:
        raise ValueError(f"<{code}>: no se pueden distinguir los niveles numéricos originales.")
    with Keymap(original_map.encode()) as km:
        canonical = [km.canonical(v) for v in levels[:2]]
        result, preserve = [], []
        for num in (False, True):
            symbol, mods = km.sample(code, (True, False, False, False, False, False), numlock=num)
            if symbol not in canonical:
                raise ValueError(f"<{code}>: Shift usa un nivel original no compatible ({symbol}).")
            result.append(canonical.index(symbol) + 1)
            preserve.append("Shift" in mods)
    return (*result, *preserve)


def keypad_declaration(code, symbols, original=(), *, original_map=None):
    from .physical_keys import KEYPAD_CODES
    if code not in KEYPAD_CODES or code == "NMLK":
        raise ValueError("Not an editable keypad character key")
    values = list(_levels(symbols))
    if code in KEYPAD_OPERATORS and not original:
        raise ValueError(f"<{code}>: se requiere el mapa original para proteger niveles especiales.")
    if values[1] == "NoSymbol":
        values[1] = values[0]
    if len(original) > 4:
        if code not in KEYPAD_OPERATORS or len(original) != 5:
            raise ValueError(f"<{code}>: niveles especiales del teclado numérico no compatibles.")
        # Keep the native fifth level explicitly: replacing the type with the
        # mixed keypad type would discard it (or change its effective state).
        for index in (2, 3):
            if values[index] == "NoSymbol":
                values[index] = values[0] if index == 2 else values[2]
        return (f'replace key <{code}> {{ type[Group1] = "CTRL+ALT", '
                f'symbols[Group1] = [ {", ".join(values + [original[4]])} ] }};')
    if not any(value != "NoSymbol" for value in values[2:]):
        # A plain two-level declaration can be inferred as TWO_LEVEL or
        # ALPHABETIC if the user enters ordinary letters. Specify KEYPAD.
        if code in KEYPAD_OPERATORS or code == "KPEN":
            if values[0] == values[1]:
                return f'replace key <{code}> {{ type[Group1] = "ONE_LEVEL", [ {values[0]} ] }};'
            raise ValueError(f"<{code}>: este operador no distingue NumLock en el mapa original.")
        return (f'replace key <{code}> {{ type[Group1] = "KEYPAD", '
                f'symbols[Group1] = [ {", ".join(values[:2])} ] }};')
    if code in KEYPAD_OPERATORS or code == "KPEN":
        kind = keypad_types.CONSTANT
    else:
        kind = keypad_types.digit_type(*_keypad_shift_policy(code, original_map or compile_layout("es")))
    return (f'replace key <{code}> {{ type[Group1] = "{kind}", '
            f'symbols[Group1] = [ {", ".join(values)} ] }};')


def verify_keypad_edit(source, code, symbols, *, original_map=None):
    """Check requested physical states and preserve native extra levels."""
    text = _compile_edit(source)
    values = list(_levels(symbols))
    if values[1] == "NoSymbol":
        values[1] = values[0]
    baseline = original_map or compile_layout("es")
    original = parse_symbols(baseline).get(code, [])
    operator_shift = code in KEYPAD_OPERATORS and len(original) == 5
    actual_levels = parse_symbols(text).get(code, [])
    if original[4:] != actual_levels[4:] and original_map is not None:
        raise ValueError(f"<{code}>: la edición alteraría niveles especiales superiores.")
    from .shortcut_layers import Keymap, STATES
    with Keymap(text.encode()) as keymap:
        for num_lock in (False, True):
            # Verify physical RAlt and both NumLock states.
            for modifiers, index in (((), 0 if operator_shift else int(num_lock)), (("altgr",), 2),
                                     (("shift", "altgr"), 3)):
                if values[index] == "NoSymbol":
                    continue
                actual = keymap.sample(code, ("shift" in modifiers, False, False, False,
                                              False, "altgr" in modifiers),
                                       logical_lock=True, numlock=num_lock)[0]
                if actual != keymap.canonical(values[index]):
                    raise ValueError(f"<{code}>: XKB no aplica {values[index]} con "
                                     f"{'+'.join(modifiers) or 'Normal'} "
                                     f"(NumLock {'activo' if num_lock else 'inactivo'}): {actual}. "
                                     "Comprueba que la distribución base dispone de AltGr.")
            if operator_shift:
                expected = values[1]
            elif code in KEYPAD_OPERATORS or code == "KPEN":
                expected = values[int(num_lock)]
            else:
                expected = values[_keypad_shift_policy(code, baseline)[int(num_lock)] - 1]
            if expected != "NoSymbol":
                shifted = keymap.sample(code, (True, False, False, False, False, False),
                                        numlock=num_lock)[0]
                if shifted != keymap.canonical(expected):
                    raise ValueError(f"<{code}>: el estado Shift/NumLock no coincide ({shifted}).")
        if original_map:
            _verify_control_alt(original_map, keymap, code)
            # If the user only adds AltGr levels, every previously usable
            # non-AltGr state must remain identical (including consumed mods).
            with Keymap(original_map.encode()) as before:
                if all(before.sample(code, (operator_shift and num, False, False, False, False, False),
                                     numlock=False if operator_shift else num)[0]
                       == keymap.canonical(values[int(num)]) for num in (False, True)):
                    for state in STATES:
                        if state[-1]:
                            continue
                        for num in (False, True):
                            if before.sample(code, state, numlock=num) != keymap.sample(code, state, numlock=num):
                                raise ValueError(f"<{code}>: la edición alteraría un estado anterior sin AltGr.")


def edit_symbols_source(source, declarations):
    """Append overrides inside the sole symbols section, preserving includes.
    Quoted strings and comments cannot be mistaken for section delimiters.
    """
    token = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\bxkb_symbols\b|[{}]', re.S)
    tokens = [m for m in token.finditer(source)
              if not m.group().startswith(("//", "/*", '"'))]
    sections = [i for i, m in enumerate(tokens) if m.group() == "xkb_symbols"]
    if len(sections) != 1:
        raise ValueError("La edición directa requiere un archivo XKB con una sola sección de símbolos")
    start = sections[0] + 1
    if start >= len(tokens) or tokens[start].group() != "{":
        raise ValueError("Sección XKB inválida")
    depth = 0
    for m in tokens[start:]:
        depth += 1 if m.group() == "{" else -1 if m.group() == "}" else 0
        if depth == 0:
            return source[:m.start()] + "\n" + "\n".join(declarations) + "\n" + source[m.start():]
    raise ValueError("Sección XKB sin cierre")
