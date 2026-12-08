import tempfile
import unittest
from pathlib import Path

from uok_backends import shortcut_layers as layers
import test_ctrl_shortcuts as ctrl_tests


def state(*mods):
    return tuple(mod in mods for mod in layers.MODS)


class LayerTests(unittest.TestCase):
    def test_layer_selection_and_altgr_priority(self):
        for mods, expected in ((("Control",), "ctrl"), (("Alt", "Shift"), "alt"),
                               (("Super",), "super"), (("Control", "Alt"), "ctrl_alt"),
                               (("Control", "LevelThree"), None),
                               (("Super", "Control"), None)):
            self.assertEqual(layers.shortcut_layer(state(*mods)), expected)

    def test_validate_options(self):
        layers.validate_options("qwertz", ["ctrl"], {"ctrl": {"AB01": ["z", "Z"], "AB02": None}})
        for ref, enabled, overrides in (("bad", ["ctrl"], {}),
                                        ("qwerty", ["ctrl", "ctrl"], {}),
                                        ("qwerty", ["ctrl"], {"alt": {}}),
                                        ("qwerty", ["ctrl"], {"ctrl": {"AB01": ["z"]}})):
            with self.assertRaises(ValueError):
                layers.validate_options(ref, enabled, overrides)

    def test_emit_preserves_modifiers(self):
        table = {state(): ("j", ()), state("Control"): ("c", ("Control",)),
                 state("Shift", "Alt"): ("C", ("Shift", "Alt"))}
        symbols, types = layers.emit_key("AB03", table)
        self.assertIn("j, c, C", symbols)
        self.assertIn("preserve[Control] = Control;", types)
        self.assertIn("preserve[Shift+Alt] = Shift+Alt;", types)


@unittest.skipUnless(ctrl_tests.has_modern_xkbcli(), "requires xkbcli >= 1.13")
class RealLayerTests(unittest.TestCase):
    def test_all_reference_layouts_and_native_groups(self):
        for reference in layers.REFERENCES:
            with self.subTest(reference=reference), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "probe"
                count = layers.create_probe(ctrl_tests.SOURCE, root, reference)
                self.assertEqual(count, 5)
                with layers.Keymap(layers.compile_map("es," + layers.PROBE_ID + ",de", root)) as km, \
                     layers.Keymap(layers.compile_map(layers.REFERENCES[reference])) as ref, \
                     layers.Keymap(layers.compile_map("de")) as german:
                    for mods in (("Control",), ("Alt",), ("Super",), ("Control", "Alt")):
                        sym, preserved = km.sample("AB03", state(*mods), 1)
                        self.assertEqual(sym, ref.sample("AB03", state())[0])
                        self.assertTrue(set(mods).issubset(preserved))
                    self.assertEqual(km.sample("AB03", state("LevelThree"), 1)[0], "exclamdown")
                    for key in ("AB01", "AD06"):
                        self.assertEqual(km.sample(key, state("Control"), 2),
                                         german.sample(key, state("Control")))

    def test_overrides_disable_and_two_three_level_keys(self):
        source = ctrl_tests.SOURCE.replace(
            "key <AB05>", "key <AE01> { [ exclam, exclamdown, 1 ] };\\n"
            "    key <AD12> { [ minus, underscore ] };\\n    key <AB05>").replace("\\n", "\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "probe"
            layers.create_probe(source, root, "qwerty", ["ctrl", "alt"],
                                {"ctrl": {"AB03": ["x", "X"], "AB02": None}})
            with layers.Keymap(layers.compile_map(layers.PROBE_ID, root)) as km:
                self.assertEqual(km.sample("AB03", state("Control"))[0], "x")
                self.assertEqual(km.sample("AB03", state("Control", "Shift"))[0], "X")
                self.assertEqual(km.sample("AB02", state("Control"))[0], "q")
                self.assertEqual(km.sample("AB03", state("Alt"))[0], "c")
                self.assertEqual(km.sample("AB03", state("Super"))[0], "j")
