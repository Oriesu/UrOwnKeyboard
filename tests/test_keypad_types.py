import shutil
import unittest
from uok_backends import keypad_types, layout_preview as preview
from uok_backends.shortcut_layers import Keymap, STATES


@unittest.skipUnless(shutil.which("xkbcomp"), "xkbcomp unavailable")
class KeypadTypeTests(unittest.TestCase):
    def test_all_non_altgr_states_preserved(self):
        original = preview.compile_layout("es")
        levels = preview.parse_symbols(original)
        for code in (*[f"KP{i}" for i in range(10)], "KPDL", "KPEN"):
            with self.subTest(code=code):
                values = levels[code][:2]
                if len(values) == 1:
                    values *= 2
                values += ["a", "A"]
                declaration = preview.keypad_declaration(code, values, levels[code], original_map=original)
                source = 'default xkb_symbols "basic" { include "es" ' + declaration + ' };'
                preview.verify_keypad_edit(source, code, values, original_map=original)
                resolved = preview._compile_edit(source)
                with Keymap(original.encode()) as old, Keymap(resolved.encode()) as new:
                    for lock in (False, True):
                        for state in STATES:
                            if not state[-1]:
                                self.assertEqual(old.sample(code, state, numlock=lock),
                                                 new.sample(code, state, numlock=lock))

    def test_merge_and_verify(self):
        source = 'default xkb_symbols "basic" { include "es" ' + preview.keypad_declaration(
            "KP7", ["KP_Home", "KP_7", "a", "A"]) + ' };'
        generated = b'default partial xkb_types "basic" { virtual_modifiers Alt; };\n'
        merged = keypad_types.merge(source, generated)
        self.assertIn(keypad_types.declarations(source)["KP7"].encode(), merged)
        self.assertIn(b'virtual_modifiers Alt;', merged)
        with self.assertRaises(ValueError):
            keypad_types.verify_compiled(source, preview.compile_layout("es"))


    def test_native_shift_policy_variants(self):
        for off, on, preserve_off, preserve_on in ((1, 1, False, False), (2, 1, False, False), (1, 2, True, True)):
            kind = keypad_types.digit_type(off, on, preserve_off, preserve_on)
            source = f'default xkb_symbols "basic" {{ replace key <KP7> {{ type[Group1] = "{kind}", [ KP_Home, KP_7, a, A ] }}; }};'
            definitions = keypad_types.types_for(source)
            self.assertIn(f"map[Shift] = Level{off};".encode(), definitions)
            self.assertIn(f"map[Shift+NumLock] = Level{on};".encode(), definitions)
            self.assertEqual(b"preserve[Shift] = Shift;" in definitions, preserve_off)
            self.assertEqual(b"preserve[Shift+NumLock] = Shift;" in definitions, preserve_on)
