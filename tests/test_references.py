import unittest
from uok_backends import bindings as b, references, manual_shortcuts as compiler


class ReferencesTests(unittest.TestCase):
    def test_limit_is_not_a_draft(self):
        data = {"version": 2, "reference": "qwerty",
                "rules": {"Ctrl+H": "undo", "Ctrl+Shift+H": "redo", "Alt+V": "Alt+B"}}
        live, drafts = b.split_rules(data)
        self.assertEqual(len(live["bindings"]), 3)
        self.assertFalse(drafts)
        with self.assertRaisesRegex(ValueError, "dos grupos"):
            b.project(data)
        del data["rules"]["Alt+V"]
        self.assertFalse(b.project(data)[1])

    def test_unsupported_is_separate(self):
        data = {"version": 2, "reference": "qwerty",
                "rules": {"Ctrl+H": "undo", "Ctrl+J": "disabled", "Super+P": "shot-area"}}
        live, drafts = b.project(data)
        self.assertEqual(len(live["bindings"]), 1)
        self.assertEqual(set(drafts), {"Ctrl+J", "Super+P"})

    @unittest.skipUnless("us+dvorak" in references.catalogue(), "no XKB catalogue")
    def test_extra_variant(self):
        data = {"version": 2, "reference": "us+dvorak", "rules": {}}
        self.assertEqual(b.automatic(data, "Ctrl+H"), "Ctrl+D")
        live, _ = b.project(data)
        symbols = compiler.build_publication('default xkb_symbols "basic" { include "es" };',
                                             live, "uok_test", verify=False)
        self.assertIn('include "us(dvorak)"', symbols)
        plan = compiler.read_publication_plan(symbols)
        self.assertEqual(plan["groups"][0]["layout"], "uok_test")
        self.assertEqual(plan["states"]["altgr"], 0)

    def test_catalogue_is_restricted(self):
        for name in ('../etc', 'us")', 'uok_custom', 'xx+../abc'):
            with self.assertRaises(ValueError):
                b.decode({"version": 2, "reference": name, "rules": {}})

    def test_actions_roundtrip(self):
        for name, (_, _, combo) in b.CATALOG.items():
            self.assertEqual(b.steps(name), combo or name)
