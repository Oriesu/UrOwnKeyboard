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
