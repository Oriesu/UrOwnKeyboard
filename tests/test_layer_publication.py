import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from uok_backends import user_xkb as xkb, shortcut_layers as layers
from test_ctrl_shortcuts import SOURCE, has_modern_xkbcli


class LayerPublicationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        self.root = home / ".config/xkb"
        source = home / "original"
        source.write_text(SOURCE)
        self.ctrl = {"id": "ctrl_probe", "name": "Ctrl", "xkb_file": str(source),
                     "shortcut_probe": xkb.PROBE_MARKER}
        self.layers = {"id": "layers_probe", "name": "Layers", "xkb_file": str(source),
                       "shortcut_probe": xkb.LAYER_MARKER,
                       "shortcut_options": {"reference": "qwerty", "layers": list(layers.LAYERS),
                                            "overrides": {}}}
        self.rules = self.root / "rules/evdev.post"
        self.registry = self.root / "rules/evdev.xml"
        self.addCleanup(patch.stopall)
        patch("pathlib.Path.home", return_value=home).start()
        patch.dict("os.environ", {"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config")}).start()

    def test_exact_rules_for_each_combination(self):
        self.assertIsNone(xkb._shared_rules({}))
        self.assertEqual(xkb._shared_rules({xkb.CTRL_SID: None}), xkb.ctrl_shortcuts.rules_text().encode())
        self.assertEqual(xkb._shared_rules({xkb.LAYER_SID: None}), layers.rules_text().encode())
        combined = xkb._shared_rules({xkb.CTRL_SID: None, xkb.LAYER_SID: None})
        self.assertEqual(combined.count(b"uok_ctrl_probe = "), 5)
        self.assertEqual(combined.count(b"uok_layers_probe = "), 5)

    def test_reserved_layer_identity(self):
        profile = dict(self.layers)
        profile.pop("shortcut_probe")
        with self.assertRaises(xkb.PublicationError):
            xkb.publish(profile)

    @unittest.skipUnless(has_modern_xkbcli(), "requires xkbcli >= 1.13")
    def test_real_coexistence_and_removal_in_both_orders(self):
        for first, second in ((self.ctrl, self.layers), (self.layers, self.ctrl)):
            with self.subTest(first=first["id"]):
                xkb.publish(first)
                old_rules = self.rules.read_bytes()
                xkb.publish(second)
                self.assertEqual(xkb.published_source_id(first), xkb.source_id(first))
                self.assertEqual(xkb.published_source_id(second), xkb.source_id(second))
                xkb.unpublish(second, [])
                self.assertEqual(self.rules.read_bytes(), old_rules)
                self.assertEqual(xkb.published_source_id(first), xkb.source_id(first))
                xkb.unpublish(first, [])
                self.assertFalse(self.rules.exists())
                self.assertFalse(self.registry.exists())

    @unittest.skipUnless(has_modern_xkbcli(), "requires xkbcli >= 1.13")
    def test_live_failure_preserves_existing_ctrl(self):
        xkb.publish(self.ctrl)
        rules, xml = self.rules.read_bytes(), self.registry.read_bytes()
        with patch.object(xkb, "_verify_live_probes", side_effect=xkb.PublicationError("failed")):
            with self.assertRaises(xkb.PublicationError):
                xkb.publish(self.layers)
        self.assertEqual(self.rules.read_bytes(), rules)
        self.assertEqual(self.registry.read_bytes(), xml)
        self.assertEqual(xkb.published_source_id(self.ctrl), xkb.CTRL_SID)
        self.assertFalse((self.root / "types" / xkb.LAYER_SID).exists())

    @unittest.skipUnless(has_modern_xkbcli(), "requires xkbcli >= 1.13")
    def test_modified_layer_types_block_shared_mutation(self):
        xkb.publish(self.layers)
        target = self.root / "types" / xkb.LAYER_SID
        target.write_text("external edit")
        with self.assertRaises(xkb.PublicationError):
            xkb.publish(self.ctrl)
        with self.assertRaises(xkb.PublicationError):
            xkb.unpublish(self.layers, [])
        self.assertEqual(target.read_text(), "external edit")

    @unittest.skipUnless(has_modern_xkbcli(), "requires xkbcli >= 1.13")
    def test_combined_map_preserves_native_and_ctrl_groups(self):
        xkb.publish(self.ctrl)
        xkb.publish(self.layers)
        ctrl = (False, False, True, False, False, False)
        with layers.Keymap(layers.compile_map("es," + xkb.CTRL_SID + "," + xkb.LAYER_SID + ",de")) as combined:
            with layers.Keymap(layers.compile_map("es")) as spanish, layers.Keymap(layers.compile_map("de")) as german:
                for key in ("AB01", "AB02", "AB03", "AB04", "AD06"):
                    self.assertEqual(combined.sample(key, ctrl, 0), spanish.sample(key, ctrl))
                    self.assertEqual(combined.sample(key, ctrl, 3), german.sample(key, ctrl))
            for group in (1, 2):
                for key, symbol in (("AB01", "z"), ("AB02", "x"), ("AB03", "c"), ("AB04", "v")):
                    actual, preserved = combined.sample(key, ctrl, group)
                    self.assertEqual(actual, symbol)
                    self.assertIn("Control", preserved)
