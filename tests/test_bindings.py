import json
import unittest
from uok_backends import bindings as b


class BindingTests(unittest.TestCase):
    def setUp(self):
        self.data = b.decode({"version": 1, "reference": "qwerty", "bindings": []})

    def test_equivalence(self):
        b.assign(self.data, "ctrl+AC06", "undo")
        b.assign(self.data, "Ctrl+H", "Ctrl+Z")
        self.assertEqual(b.sources(self.data, "undo"), ["Ctrl+H", "Ctrl+Z (auto)"])
        with self.assertRaises(b.Conflict):
            b.assign(self.data, "ctrl+H", "copy")
        b.assign(self.data, "ctrl+H", "copy", True)
        self.assertEqual(b.sources(self.data, "undo"), ["Ctrl+Z (auto)"])

    def test_manual_over_auto(self):
        b.assign(self.data, "Ctrl+Z", "copy")
        self.assertEqual(b.sources(self.data, "undo"), [])
        del self.data["rules"]["Ctrl+Z"]
        self.assertEqual(b.resolve(self.data, "Ctrl+Z"), "Ctrl+Z")

    def test_both_prefix_directions(self):
        for first, second in [("Ctrl+K", "Ctrl+K, C"), ("Ctrl+K, C", "Ctrl+K")]:
            data = b.decode(self.data)
            b.assign(data, first, "copy")
            with self.assertRaises(ValueError):
                b.assign(data, second, "paste", True)

    def test_sequence_and_macro(self):
        b.assign(self.data, "Ctrl+K, C", "select-all, wait:150, copy")
        b.assign(self.data, "Ctrl+K, U", "undo")
        engine = b.Preview(self.data)
        self.assertTrue(engine.feed("Ctrl+K", 0).startswith("Esperando"))
        self.assertEqual(engine.feed("C", .2), "Ctrl+A, wait:150, Ctrl+C")
        engine.feed("Ctrl+K", 1)
        self.assertEqual(engine.feed("Escape", 1.1), "Cancelada")
        engine.feed("Ctrl+K", 2)
        self.assertEqual(engine.feed("Ctrl+C", 4), "Copiar · Ctrl+C")

    def test_roundtrip(self):
        b.assign(self.data, "Ctrl+H", "undo")
        b.assign(self.data, "Shift+Ctrl+H", "redo")
        live, drafts = b.project(self.data)
        self.assertFalse(drafts)
        self.assertEqual(b.decode(live), self.data)
        b.assign(self.data, "Ctrl+K, Ctrl+C", "terminal")
        self.assertEqual(b.project(self.data)[0], live)
        self.assertEqual(b.parse_json(json.dumps(self.data)), self.data)

    def test_duplicate_import(self):
        with self.assertRaises(ValueError):
            b.parse_json('{"version":2,"reference":"original","rules":{"Ctrl+H":"copy","Ctrl+H":"undo"}}')

    def test_unsupported(self):
        for value in ("disabled", "terminal", "Alt+X", "copy, paste"):
            b.assign(self.data, "Ctrl+H", value, True)
            self.assertIn("Ctrl+H", b.project(self.data)[1])

    def test_reference(self):
        self.data["reference"] = "qwertz"
        self.assertEqual(b.sources(self.data, "undo"), ["Ctrl+Y (auto)"])
        self.assertIsNone(b.automatic(self.data, "Ctrl+Altgr+H"))


    def test_full_physical_rows_and_capture(self):
        service = b.service
        labels = [key for row in service.ROWS for key in row]
        from uok_backends import physical_keys
        self.assertEqual(len(labels), len(set(labels)))
        self.assertTrue(physical_keys.ISO_POSITIONS <= set(service.PHYSICAL.values()))
        self.assertEqual(set(service.PHYSICAL.values()), physical_keys.supported_positions())
        if physical_keys.evdev_keycodes():
            self.assertEqual(set(service.HARDWARE.values()), set(labels))
        for code, label in ((10, "1"), (20, "AE11"), (34, "AD11"),
                            (47, "AC10"), (49, "TLDE"), (51, "BKSL"),
                            (59, "AB08"), (94, "LSGT")):
            self.assertEqual(service.HARDWARE[code], label)
        for source, target in (("Ctrl+AE01", "Ctrl+minus"), ("Alt+LSGT", "Alt+5"),
                               ("Super+AB08", "Super+comma"), ("Ctrl+AC10", "Ctrl+ntilde")):
            b.assign(self.data, source, target)
        live, drafts = b.project(self.data)
        self.assertFalse(drafts)
        self.assertEqual(b.decode(live), self.data)
        self.assertEqual(b.trigger("Ctrl+AE01"), "Ctrl+1")
        self.assertEqual(b.steps("Alt+!"), "Alt+exclam")
        self.assertEqual(b.steps("Ctrl+ñ"), "Ctrl+ntilde")

    def test_automatic_numbers_and_punctuation(self):
        self.data["reference"] = "azerty"
        self.assertEqual(b.resolve(self.data, "Ctrl+1"), "Ctrl+ampersand")
        self.assertEqual(b.resolve(self.data, "Ctrl+Shift+1"), "Ctrl+Shift+1")
        self.data["reference"] = "qwerty"
        self.assertEqual(b.resolve(self.data, "Ctrl+AE11"), "Ctrl+minus")
        self.assertEqual(b.resolve(self.data, "Ctrl+Shift+AE11"), "Ctrl+Shift+underscore")
        self.assertIsNone(b.automatic(self.data, "Ctrl+Altgr+1"))

    def test_reset_exact_layer_preserves_reference_and_other_layers(self):
        for source, target in (("Ctrl+H", "undo"), ("Ctrl+K, C", "copy"),
                               ("Ctrl+Shift+H", "redo"), ("Alt+H", "paste"),
                               ("Ctrl+Altgr+1", "Ctrl+Altgr+2")):
            b.assign(self.data, source, target)
        result = b.reset_layer(self.data, ["Ctrl"])
        self.assertEqual(set(result["rules"]), {"Ctrl+Shift+H", "Alt+H", "Ctrl+Altgr+1"})
        self.assertEqual(result["reference"], self.data["reference"])
        self.assertEqual(len(self.data["rules"]), 5)
        self.assertEqual(b.layer_rules(self.data, ["altgr", "ctrl"]), ["Ctrl+Altgr+1"])

    def test_special_keys_are_physical_and_draft_when_not_supported(self):
        b.assign(self.data, "Ctrl+KP7", "Ctrl+Z")
        b.assign(self.data, "Alt+F24", "Alt+F1")
        b.assign(self.data, "Ctrl+H", "Ctrl+KP_Home")
        live, drafts = b.project(self.data)
        self.assertEqual(len(live["bindings"]), 1)
        self.assertEqual(live["bindings"][0]["trigger"]["key"], "KP7")
        self.assertEqual(set(drafts), {"Alt+F24", "Ctrl+H"})
        self.assertEqual(b.decode(live)["rules"], {"Ctrl+KP7": "Ctrl+Z"})
        self.assertEqual(b.steps("Ctrl+KP_1"), "Ctrl+KP_1")
        self.assertNotEqual(b.trigger("Ctrl+KP1"), b.trigger("Ctrl+1"))
        self.assertEqual(b.trigger("Alt+FK24"), "Alt+F24")
        self.assertEqual(b.parse_json(json.dumps(self.data)), self.data)

    def test_original_preview_normal_shift_altgr_and_combination(self):
        symbols = ["a", "A", "at", "U20AC"]
        self.assertEqual(b.original_level(symbols, ["ctrl"]), "a")
        self.assertEqual(b.original_level(symbols, ["shift"]), "A")
        self.assertEqual(b.original_level(symbols, ["ctrl", "altgr"]), "at")
        self.assertEqual(b.original_level(symbols, ["shift", "altgr"]), "U20AC")
        self.assertIsNone(b.original_level(["a", "A"], ["altgr"]))
        self.assertIsNone(b.original_level(["NoSymbol"], []))
