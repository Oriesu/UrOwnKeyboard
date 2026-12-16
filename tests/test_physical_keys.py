"""Regression tests for the shared physical position model without a display."""
import os
import unittest
from unittest.mock import patch, Mock
from pathlib import Path
import ast
import tempfile

from uok_backends import physical_keys as k, bindings as b, manual_shortcuts as compiler

ROOT = Path(__file__).resolve().parents[1]


class PositionTests(unittest.TestCase):
    def test_numeric_codes_and_aliases_are_distinct(self):
        text = """
        xkb_keycodes "test" {
            <AC06> = 100;
            <AB04> = 43;
            alias <AC12> = <BKSL>;
            <BKSL> = 51;
            <AE13> = 132;
        };"""
        codes = k.parse_keycodes(text)
        self.assertEqual(codes, {100: "AC06", 43: "AB04", 51: "BKSL", 132: "AE13"})
        self.assertEqual(k.captured_label(100, codes), "H")
        self.assertEqual(k.captured_label(43, codes), "V")
        with self.assertRaises(ValueError):
            k.captured_label(55, codes)
        self.assertEqual(k.parse_keycodes("<AC06> = 42; <AB04> = 42;"), {})

    def test_layout_rows_do_not_assume_physical_device_geometry(self):
        codes = {10: "AE01", 38: "AC01", 94: "LSGT", 132: "AE13",
                 97: "AB11", 50: "LFSH", 51: "BKSL"}
        self.assertEqual(k.layout_positions(codes, {}),
                         {"AE01", "AC01", "LSGT", "BKSL"})
        positions = k.layout_positions(codes, {"AE13": ["yen"], "AB11": ["NoSymbol"]})
        self.assertIn("AE13", positions)
        self.assertNotIn("AB11", positions)
        self.assertNotIn("LFSH", positions)
        self.assertEqual(k.rows(positions), (("AE01", "AE13"), (), ("AC01", "BKSL"), ("LSGT",)))

    def test_wayland_does_not_read_xwayland(self):
        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":1"}, clear=True), \
                patch.object(k, "evdev_keycodes", return_value={99: "AC06"}), \
                patch.object(k.subprocess, "run") as run:
            self.assertEqual(k.session_keycodes(), {99: "AC06"})
            run.assert_not_called()

    def test_x11_reads_current_mapping_instead_of_guessing(self):
        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11", "DISPLAY": ":1"}, clear=True), \
                patch.object(k.subprocess, "run", return_value=Mock(returncode=0, stdout="<AC06> = 100;")) as run:
            self.assertEqual(k.session_keycodes(), {100: "AC06"})
            self.assertEqual(run.call_args.args[0], ["xkbcomp", "-xkb", ":1", "-"])
        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11", "DISPLAY": ":1"}, clear=True), \
                patch.object(k.subprocess, "run", side_effect=FileNotFoundError), \
                patch.object(k, "evdev_keycodes") as native:
            self.assertEqual(k.session_keycodes(), {})
            native.assert_not_called()

    def test_unknown_session_has_no_assumed_keycodes(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(k.session_keycodes(), {})

    def test_main_editor_uses_same_rows_as_shortcut_panel(self):
        # Exercise the actual pure layout helper in the editor without GTK.
        module = ast.parse((ROOT / "uok-layout-editor.py").read_text())
        nodes = [node for node in module.body if
                 (isinstance(node, ast.FunctionDef) and node.name == "layout_rows") or
                 (isinstance(node, ast.Assign) and any(
                     getattr(t, "id", None) in {"_ROW_FRAMES", "_BOTTOM_ROW", "_EDITOR_LABELS"}
                     for t in node.targets))]
        ns = {"physical_keys": k}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "<editor>", "exec"), ns)
        positions = {"AE01", "AE13", "AC06", "AB11", "LSGT"}
        rows = ns["layout_rows"](positions)
        editor = tuple(tuple(code for code, _, _ in row if k.is_alphanumeric(code)) for row in rows[:4])
        self.assertEqual(editor, k.rows(positions))

    @unittest.skipUnless({"AE13", "AB11"} <= k.supported_positions(), "XKB JIS positions unavailable")
    def test_jis_positions_roundtrip_and_compile(self):
        config, drafts = b.project({"version": 2, "reference": "jp", "rules": {
            "Ctrl+H": "Ctrl+Z", "Ctrl+Shift+H": "Ctrl+Shift+Z",
            "Alt+AE13": "Alt+minus", "Alt+AB11": "Alt+period"}})
        self.assertFalse(drafts)
        self.assertEqual(set(e["trigger"]["key"] for e in config["bindings"]),
                         {"AC06", "AE13", "AB11"})
        original = 'default xkb_symbols "basic" { include "jp" };'
        symbols, manifest, _ = compiler.build(original, config, False, sid="uok_test")
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"XKB_CONFIG_EXTRA_PATH": d}):
            root = Path(d)
            (root / "types").mkdir()
            (root / "symbols").mkdir()
            (root / "types/uok_test").write_bytes(compiler.publication_types(config, "uok_test"))
            (root / "symbols/uok_test").write_text(symbols)
            source = (b'xkb_keymap { xkb_keycodes { include "evdev+aliases(qwerty)" }; '
                      b'xkb_types { include "complete+uok_test(basic)" }; '
                      b'xkb_compatibility { include "complete" }; '
                      b'xkb_symbols { include "pc+uok_test+uok_test(uok_shortcuts_1):2+'
                      b'uok_test(uok_shortcuts_2):3+es:4+inet(evdev)" }; };')
            with compiler.xkb.Keymap(source) as km:
                compiler.verify_shared(km, config, manifest)
                alt = (False, False, False, True, False, False)
                self.assertEqual(km.sample("AE13", alt, manifest["states"]["alt"])[0], "minus")
                self.assertEqual(km.sample("AB11", alt, manifest["states"]["alt"])[0], "period")
