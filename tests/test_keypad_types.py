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


    def test_numeric_glyph_assignments_from_editor(self):
        original = preview.compile_layout("es")
        values = ["KP_Right", "8", "3", "1"]
        declaration = preview.keypad_declaration("KP6", values, original_map=original)
        source = 'default xkb_symbols "basic" { include "es" ' + declaration + ' };'
        preview.verify_keypad_edit(source, "KP6", values, original_map=original)
        with Keymap(preview._compile_edit(source).encode()) as km:
            for num in (False, True):
                self.assertEqual(km.sample("KP6", (False,) * 6, numlock=num)[0], values[int(num)])
                self.assertEqual(km.sample("KP6", (False, False, False, False, False, True), numlock=num)[0], "3")
                self.assertEqual(km.sample("KP6", (True, False, False, False, False, True), numlock=num)[0], "1")

    def test_rules_include_every_native_group(self):
        from uok_backends.manual_shortcuts import shared_rules
        rules = shared_rules(["uok_example"])
        self.assertIn(b"! layout = types", rules)
        for group in range(1, 5):
            self.assertIn(f"! layout[{group}] = types\n  uok_example = +uok_example(basic)".encode(), rules)
        self.assertNotIn(b"layout[2]", shared_rules(["uok_example"], primary_only=True))


    def test_group_type_spelling(self):
        source = 'default xkb_symbols "basic" { replace key <KP6> { type[Group1] = "UOK_KEYPAD_PRESERVE_V1", [ KP_Right, 8, 3, 1 ] }; };'
        compiled = 'key <KP6> { type[group2] = "UOK_KEYPAD_PRESERVE_V1", symbols[Group2] = [ KP_Right, 8, 3, 1 ] };'
        keypad_types.verify_compiled(source, compiled, group=1)
        keypad_types.verify_compiled(source, compiled.replace("type[group2]", "type[2]"), group=1)
        with self.assertRaises(ValueError):
            keypad_types.verify_compiled(source, compiled, group=0)
