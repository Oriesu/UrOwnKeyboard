"""Portable, fixed XKB keypad types; no external type code from profile files."""
import re

DIGITS = "UOK_KEYPAD_PRESERVE_V1"
CONSTANT = "UOK_KEYPAD_CONSTANT_V1"
NAMES = (DIGITS, CONSTANT)
_VARIANT = re.compile(r"UOK_KEYPAD_V2_S([12])([12])_P([01])([01])")
# Only explicitly declared type references trigger inclusion; the generated
# definitions are fixed, not extracted from arbitrary profile text.
_PATTERN = re.compile(rb'\btype\s*\[\s*Group1\s*\]\s*=\s*"(UOK_KEYPAD_(?:(?:PRESERVE|CONSTANT)_V1|V2_S[12][12]_P[01][01]))"')


def declarations(source):
    raw = source.decode() if isinstance(source, bytes) else (source or "")
    raw = re.sub(r'("(?:\\.|[^"\\])*")|//[^\n]*|/\*.*?\*/',
                 lambda match: match.group(1) or " ", raw, flags=re.S)
    base = re.split(r'\bxkb_symbols\s+"[^"]+"\s*\{', raw, maxsplit=2)
    raw = base[1] if len(base) > 1 else raw
    expected = {}
    for code, body in re.findall(r'\bkey\s+<([^>]+)>\s*\{(.*?)\};', raw, re.S):
        matches = _PATTERN.findall(body.encode())
        if matches:
            expected[code] = matches[-1].decode()
        else:
            expected.pop(code, None)
    return expected


def types_for(source):
    names = set(declarations(source).values())
    if not names:
        return None
    lines = ['default partial xkb_types "basic" {',
             '    virtual_modifiers NumLock, LevelThree;']
    for name in sorted(names, key=lambda n: (NAMES.index(n) if n in NAMES else len(NAMES), n)):
        variant = _VARIANT.fullmatch(name)
        shift_off, shift_on, keep_off, keep_on = (
            tuple(map(int, variant.groups())) if variant else
            (1, 1, 0, 0) if name == DIGITS else (1, 2, 1, 1))
        lines += [f'    type "{name}" {{',
                  '        modifiers = Shift+NumLock+LevelThree;',
                  '        map[None] = Level1;',
                  f'        map[Shift] = Level{shift_off};',
                  '        map[NumLock] = Level2;',
                  f'        map[Shift+NumLock] = Level{shift_on};',
                  '        map[LevelThree] = Level3;',
                  '        map[Shift+LevelThree] = Level4;',
                  '        map[NumLock+LevelThree] = Level3;',
                  '        map[Shift+NumLock+LevelThree] = Level4;']
        if keep_off:
            lines.append('        preserve[Shift] = Shift;')
        if keep_on:
            lines.append('        preserve[Shift+NumLock] = Shift;')
        lines += ['        level_name[Level1] = "Base";',
                  '        level_name[Level2] = "Number";',
                  '        level_name[Level3] = "AltGr";',
                  '        level_name[Level4] = "Shift AltGr";',
                  '    };']
    return ("\n".join(lines) + "\n};\n").encode()



def digit_type(shift_off, shift_on, keep_off, keep_on):
    if (shift_off, shift_on, keep_off, keep_on) == (1, 1, 0, 0):
        return DIGITS
    return f"UOK_KEYPAD_V2_S{shift_off}{shift_on}_P{int(keep_off)}{int(keep_on)}"


def merge(source, generated):
    native = types_for(source)
    if not native or not generated:
        return generated or native
    # Both files are canonical UOK-generated single xkb_types sections.
    body = native.split(b"{", 1)[1].rsplit(b"};", 1)[0]
    return generated.rsplit(b"};", 1)[0] + body + b"};\n"


def verify_compiled(source, resolved, *, group=0):
    """Fail closed if the native rules discarded a declared custom type."""
    text = resolved.decode() if isinstance(resolved, bytes) else resolved
    expected = declarations(source)
    actual = {}
    bodies = {}
    for code, body in re.findall(r'\bkey\s+<([^>]+)>\s*\{(.*?)\};', text, re.S):
        matches = dict((int(index) if index else 0, name) for index, name in re.findall(
            r'\btype(?:\s*\[\s*(?:[Gg]roup)?([1-9][0-9]*)\s*\])?\s*=\s*"([^"]+)"', body))
        actual[code] = matches.get(group + 1, matches.get(0))
        if code in expected:
            bodies[code] = body.strip()
    if not expected or any(actual.get(code) != kind for code, kind in expected.items()):
        mismatches = ", ".join(f"<{code}>: {actual.get(code) or 'sin tipo explícito'} (esperado {kind}); {bodies.get(code, 'sin declaración')}"
                               for code, kind in expected.items() if actual.get(code) != kind)
        raise ValueError(f"XKB no cargó el tipo de teclado numérico UOK (grupo {group + 1}): " + mismatches)


def verify_group(source, reference, compiled, group):
    """Compare actual physical outputs in a grouped map against the single map."""
    from .shortcut_layers import Keymap
    verify_compiled(source, compiled, group=group)
    with Keymap(reference) as before, Keymap(compiled) as after:
        for code in declarations(source):
            for num in (False, True):
                for shift in (False, True):
                    for altgr in (False, True):
                        state = (shift, False, False, False, False, altgr)
                        expected = before.sample(code, state, numlock=num)
                        actual = after.sample(code, state, group, numlock=num)
                        if actual != expected:
                            raise ValueError(f"<{code}>: grupo {group + 1}, NumLock={num}, "
                                             f"Shift={shift}, AltGr={altgr}: {actual} (esperado {expected})")
