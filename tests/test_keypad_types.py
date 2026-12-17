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
                declaration = preview.keypad_declaration(code, values, levels[code])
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
        self.assertIn(b'UOK_KEYPAD_PRESERVE_V1', merged)
        self.assertIn(b'virtual_modifiers Alt;', merged)
        with self.assertRaises(ValueError):
            keypad_types.verify_compiled(source, preview.compile_layout("es"))
