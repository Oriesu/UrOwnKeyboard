import ctypes.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uok_backends import bindings as b, references, manual_shortcuts as compiler


class ReferencesTests(unittest.TestCase):
    def test_shared_group_is_not_a_draft(self):
        data = {"version": 2, "reference": "qwerty",
                "rules": {"Ctrl+H": "undo", "Ctrl+Shift+H": "redo", "Alt+V": "Alt+B"}}
        live, drafts = b.split_rules(data)
        self.assertEqual(len(live["bindings"]), 3)
        self.assertFalse(drafts)
        _, groups, states = compiler.plan(b.project(data)[0])
        self.assertEqual(len(groups), 2)
        self.assertNotEqual(states["ctrl"], states["alt"])
        self.assertEqual(states["ctrl+shift"], states["ctrl"])
        self.assertEqual(states["alt+shift"], states["alt"])
        self.assertEqual(states["ctrl+altgr"], 0)
        del data["rules"]["Alt+V"]
        self.assertFalse(b.project(data)[1])

    @unittest.skipUnless(ctypes.util.find_library("xkbcommon") and
                         Path("/usr/share/X11/xkb/symbols/us").exists(), "no XKB")
    def test_actual_shared_symbols_and_modifiers(self):
        config, _ = b.project({"version": 2, "reference": "qwerty", "rules": {
            "Ctrl+H": "undo", "Ctrl+Shift+H": "redo", "Alt+V": "Alt+B"}})
        original = 'default xkb_symbols "basic" { include "us(dvorak)" };'
        symbols, manifest, _ = compiler.build(original, config, False, sid="uok_test")
        # Direct component includes also exercise the compiled map on older
        # libxkbcommon releases without evdev.post support.
        source = (b'xkb_keymap { xkb_keycodes { include "evdev+aliases(qwerty)" }; '
                  b'xkb_types { include "complete+uok_test(basic)" }; '
                  b'xkb_compatibility { include "complete" }; '
                  b'xkb_symbols { include "pc+uok_test+uok_test(uok_shortcuts_1):2+'
                  b'uok_test(uok_shortcuts_2):3+es:4+inet(evdev)" }; };')
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"XKB_CONFIG_EXTRA_PATH": d}):
            root = Path(d)
            (root / "types").mkdir()
            (root / "symbols").mkdir()
            (root / "types/uok_test").write_bytes(compiler.publication_types(config, "uok_test"))
            (root / "symbols/uok_test").write_text(symbols)
            with compiler.xkb.Keymap(source) as km:
                compiler.verify_shared(km, config, manifest)
                self.assertEqual(km.sample("AC06", (False,) * 6)[0], "d")
                self.assertEqual(km.sample("AC06", (False,) * 6, 2)[0], "z")
                self.assertEqual(km.sample("AC06", (True,) + (False,) * 5, 2)[0], "Z")
                ctrl = (False, False, True, False, False, False)
                alt = (False, False, False, True, False, False)
                self.assertEqual(km.sample("AC06", ctrl, 2), ("z", ("Control",)))
                self.assertEqual(km.sample("AB04", ctrl, 2), ("v", ("Control",)))
                self.assertEqual(km.sample("AC06", alt, 1), ("h", ("Alt",)))
                self.assertEqual(km.sample("AB04", alt, 1), ("b", ("Alt",)))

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
