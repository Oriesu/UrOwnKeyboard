import unittest
import shutil
from unittest.mock import patch
from uok_backends import shortcut_model as model, manual_shortcuts as manual


def binding(key, mods, target, target_mods=None):
    return {"trigger": {"key": key, "modifiers": mods},
            "action": {"type": "remap", "key": target,
                       "modifiers": mods if target_mods is None else target_mods}}


def config(*bindings, reference="qwerty"):
    return {"version": 1, "reference": reference, "bindings": list(bindings)}


class ManualShortcutsTests(unittest.TestCase):
    def test_normalizes_and_rejects_duplicate_trigger(self):
        a = binding("AC06", ["shift", "ctrl"], "z")
        b = binding("AC06", ["ctrl", "shift"], "x")
        self.assertEqual(model.normalize(config(a))["bindings"][0]["trigger"]["modifiers"], ["ctrl", "shift"])
        with self.assertRaises(ValueError):
            model.normalize(config(a, b))

    def test_manual_group_only_for_exact_trigger_modifiers(self):
        _, groups, states = manual.plan(config(binding("AC06", ["ctrl"], "z")))
        self.assertEqual(len(groups), 2)
        self.assertNotEqual(states["ctrl"], states["ctrl+shift"])
        self.assertEqual(states["alt"], states["ctrl+shift"])
        self.assertEqual(states["ctrl+altgr"], 0)
        self.assertEqual(states[""], 0)

    def test_same_remap_for_shift_can_share_group(self):
        _, groups, states = manual.plan(config(binding("AC06", ["ctrl"], "z"),
                                               binding("AC06", ["ctrl", "shift"], "z")))
        self.assertEqual(len(groups), 2)
        self.assertEqual(states["ctrl"], states["ctrl+shift"])

    def test_same_position_can_have_separate_ctrl_and_alt_targets(self):
        data = config(binding("AC06", ["ctrl"], "z"), binding("AC06", ["alt"], "x"))
        symbols, manifest, _ = manual.build(
            'default xkb_symbols "basic" { include "us" };', data, False, sid="uok_test")
        self.assertIn('type[Group1] = "ALPHABETIC", symbols[Group1] = [ z, Z ]', symbols)
        self.assertIn('type[Group1] = "UOK_SC_', symbols)
        self.assertEqual(manifest["states"]["ctrl"], 2)
        self.assertEqual(manifest["states"]["ctrl+shift"], 1)
        self.assertEqual(manifest["states"]["alt"], 1)

    def test_group_budget_and_modifier_change_refused(self):
        with self.assertRaises(ValueError):
            manual.plan(config(binding("AC06", ["ctrl"], "z"),
                               binding("AC06", ["alt"], "x"),
                               binding("AC06", ["super"], "y"), reference="original"))
        with self.assertRaises(ValueError):
            manual.plan(config(binding("AC06", ["ctrl"], "z", ["alt"])))

    def test_command_is_modelled_but_not_executed_by_backend(self):
        data = config({"trigger": {"key": "AC06", "modifiers": ["ctrl"]},
                       "action": {"type": "command", "argv": ["example", "--arg"]}})
        self.assertEqual(model.normalize(data)["bindings"][0]["action"]["type"], "command")
        with self.assertRaises(ValueError):
            manual.plan(data)

    def test_original_reference_can_be_manual_only(self):
        _, groups, states = manual.plan(config(binding("AC06", ["ctrl"], "z"), reference="original"))
        self.assertEqual(len(groups), 1)
        self.assertEqual(states["alt"], 0)

    def test_emits_variant_without_changing_original_section(self):
        original = 'default partial alphanumeric_keys xkb_symbols "basic" { include "us(dvorak)" };'
        symbols, manifest, _ = manual.build(original, config(binding("AC06", ["ctrl"], "z")), verify=False)
        self.assertTrue(symbols.startswith(original))
        self.assertIn('symbols[Group1] = [ z, Z ]', symbols)
        self.assertEqual(len(manifest["groups"]), 2)

    def test_shared_group_real_rules(self):
        import test_ctrl_shortcuts as ctrl_tests
        if not ctrl_tests.has_modern_xkbcli():
            self.skipTest("requires xkbcli >= 1.13")
        manual.build_publication(ctrl_tests.SOURCE, config(
            binding("AC06", ["ctrl"], "z"),
            binding("AC06", ["ctrl", "shift"], "z"),
            binding("AB04", ["alt"], "b")), "uok_check_shared")

    @unittest.skipUnless(shutil.which("xkbcli"), "xkbcli not installed")
    def test_real_compilation(self):
        original = 'default partial alphanumeric_keys xkb_symbols "basic" { include "us(dvorak)" include "level3(ralt_switch)" };'
        manual.build(original, config(binding("AC06", ["ctrl"], "z"),
                                      binding("AC06", ["ctrl", "shift"], "z")))


    def test_keypad_requires_dedicated_group(self):
        with self.assertRaisesRegex(ValueError, "grupo dedicado"):
            manual.plan(config(binding("AC06", ["ctrl"], "z"),
                               binding("AC06", ["ctrl", "shift"], "z"),
                               binding("KP7", ["alt"], "b")))
        for key, mods in (("NMLK", ["ctrl"]), ("KP7", ["ctrl", "altgr"])):
            with self.subTest(key=key, mods=mods), self.assertRaises(ValueError):
                manual.plan(config(binding(key, mods, "z")))

    def test_keypad_real_rules_with_numlock_and_reference(self):
        import test_ctrl_shortcuts as ctrl_tests
        if not ctrl_tests.has_modern_xkbcli():
            self.skipTest("requires xkbcli >= 1.13")
        for reference, source in (
            ("original", ctrl_tests.SOURCE),
            ("qwerty", ctrl_tests.SOURCE),
            ("de+neo", ctrl_tests.SOURCE),
        ):
            with self.subTest(reference=reference, source=source):
                manual.build_publication(source, config(
                    binding("KP7", ["ctrl"], "z"),
                    binding("KP7", ["ctrl", "shift"], "z"),
                    reference=reference), "uok_check_keypad")
        manual.build_publication(ctrl_tests.SOURCE, config(
            binding("KP7", ["ctrl"], "z"),
            binding("KP7", ["ctrl", "shift"], "z"),
            binding("AB04", ["alt"], "b")), "uok_check_keypad_shared")

    def test_keypad_compiled_states_without_xkbcli(self):
        import ctypes.util
        import os
        import tempfile
        from pathlib import Path
        import test_ctrl_shortcuts as ctrl_tests
        if not ctypes.util.find_library("xkbcommon"):
            self.skipTest("requires libxkbcommon")
        for ref in ("original", "qwerty", "de+neo"):
            for extra in (False, True):
                with self.subTest(reference=ref, shared=extra):
                    additions = [binding("AB04", ["alt"], "b")] if extra else []
                    data = config(binding("KP7", ["ctrl"], "z"),
                                  binding("KP7", ["ctrl", "shift"], "z"),
                                  *additions, reference=ref)
                    sid = "uok_test"
                    symbols, manifest, _ = manual.build(ctrl_tests.SOURCE, data, False, sid=sid)
                    types = manual.publication_types(data, sid, ctrl_tests.SOURCE)
                    with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"XKB_CONFIG_EXTRA_PATH": d}):
                        root = Path(d)
                        (root / "types").mkdir()
                        (root / "symbols").mkdir()
                        (root / "symbols" / sid).write_text(symbols)
                        if types:
                            (root / "types" / sid).write_bytes(types)
                        def keymap(groups, typ):
                            return ('xkb_keymap { xkb_keycodes { include "evdev+aliases(qwerty)" }; '
                                    'xkb_types { include "complete' + typ + '" }; '
                                    'xkb_compatibility { include "complete" }; '
                                    'xkb_symbols { include "pc+' + groups + '+inet(evdev)" }; };').encode()
                        groups = sid + "".join("+" + g["layout"] +
                            ("(" + g["variant"] + ")" if g["variant"] else "") + ":" + str(i)
                            for i, g in enumerate(manifest["groups"], 2)) + "+es:4"
                        typ = "+" + sid + "(basic)" if types else ""
                        with manual.xkb.Keymap(keymap(groups, typ)) as km, manual.xkb.Keymap(keymap(sid, "")) as original:
                            manual.verify_original(km, original)
                            manual.verify_keypad(km, data, manifest)
                            if types:
                                manual.verify_shared(km, data, manifest)
                            if ref != "original":
                                manual.verify_reference(km, data, manifest)

    def test_keypad_verification_checks_numlock(self):
        from unittest.mock import Mock
        data = config(binding("KP7", ["ctrl"], "z"), reference="original")
        _, _, states = manual.plan(data)
        km = Mock()
        def sample(key, state, group, numlock=False):
            if group:
                if numlock:
                    return ("7", ("Control",))
                return manual.target_sample("z", state)
            return ("KP_Home", ())
        km.sample.side_effect = sample
        with self.assertRaises(ValueError):
            manual.verify_keypad(km, data, {"states": states})
