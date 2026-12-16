"""Integration with real GTK widgets; safe to skip on headless CI."""
import unittest
from unittest.mock import patch

try:
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk
    GTK_READY = Gtk.init_check()[0]
except (ImportError, ValueError):
    GTK_READY = False

from uok_backends import physical_keys


@unittest.skipUnless(GTK_READY, "GTK display unavailable")
class GtkGeometryTests(unittest.TestCase):
    def test_keypad_function_and_altgr_share_selected_geometry(self):
        from uok_backends import shortcut_editor
        window = Gtk.Window()
        panel = shortcut_editor.ShortcutPanel(
            window, positions=physical_keys.ISO_POSITIONS, functions=[("FK01", "F1", 1.0)],
            keypad=True, original_symbols={"AC01": ["a", "A", "at", "U20AC"]}, geometry="iso")
        window.add(panel)
        try:
            self.assertIn("F1", panel.keys)
            self.assertIn("Space", panel.keys)
            self.assertIn("Escape", panel.keys)
            self.assertIn("BackSpace", panel.keys)
            self.assertIn("KP7", panel.keys)
            self.assertIn("LSGT", panel.keys)
            altgr = next(w for w in panel.mods if w.get_label() == "AltGr")
            altgr.set_active(True)
            self.assertIn("at", panel.keys["A"].get_tooltip_text())
            self.assertEqual(panel.physical("KP7"), "Ctrl+Altgr+KP7")
            panel.set_positions(physical_keys.ISO_POSITIONS - {"LSGT"}, keypad=False,
                                functions=[("FK24", "F24", 1.0)], geometry="ansi")
            self.assertNotIn("KP7", panel.keys)
            self.assertNotIn("LSGT", panel.keys)
            self.assertIn("F24", panel.keys)
            self.assertNotIn("F1", panel.keys)
            panel.data["rules"]["Ctrl+Altgr+A"] = "Ctrl+Altgr+B"
            panel.data["rules"]["Ctrl+A"] = "Ctrl+Z"
            with patch.object(shortcut_editor, "message", return_value=True):
                panel.reset_selected_layer()
            self.assertEqual(panel.data["rules"], {"Ctrl+A": "Ctrl+Z"})
        finally:
            window.destroy()

    def test_function_label_and_hardware_evidence(self):
        from uok_backends import shortcut_editor
        hardware = {"FK01", "FK13", "FK19", "I179"}
        symbols = {"FK01": ["F1"] * 4, "FK13": ["XF86Tools"], "I179": ["XF86Tools"]}
        window = Gtk.Window()
        with patch.object(physical_keys, "native_special_editability", return_value=frozenset({"FK01", "FK19"})):
            panel = shortcut_editor.ShortcutPanel(window, positions={"AC01"},
                functions=physical_keys.function_row(hardware, symbols=symbols),
                keypad=False, original_symbols=symbols, hardware=hardware)
        window.add(panel)
        try:
            self.assertEqual(panel.keys["F1"].get_label(), "F1")
            self.assertNotIn("F13", panel.keys)
            self.assertEqual(panel.keys["F19"].get_label(), "FK19\n—")
            self.assertIn("no verificadas", panel.keys["F19"].get_tooltip_text())
            self.assertNotIn("I179", panel.function_codes)  # fixed symbol is not displayed
        finally:
            window.destroy()

    def test_zoom_keeps_two_labels_and_independent_geometry(self):
        from uok_backends import shortcut_editor
        window = Gtk.Window()
        panel = shortcut_editor.ShortcutPanel(window, positions={"AC01"}, functions=[],
                                             keypad=False, original_symbols={"AC01": ["a", "A"]})
        window.add(panel)
        try:
            self.assertEqual(len(panel.keys["A"].get_label().splitlines()), 2)
            same_key = panel.keys["A"]
            before = same_key.get_size_request()
            panel.zoom.controls.get_children()[0].clicked()
            self.assertEqual(panel.zoom.percent, 97.5)
            self.assertEqual(panel.zoom.reset.get_label(), "97,5%")
            panel.zoom.controls.get_children()[2].clicked()
            self.assertEqual(panel.zoom.percent, 100)
            panel.zoom.change(-20)
            after = panel.keys["A"].get_size_request()
            self.assertIs(panel.keys["A"], same_key)
            self.assertLess(after.width, before.width)
            self.assertLess(after.height, before.height)
            self.assertEqual(panel.positions, {"AC01"})
            self.assertEqual(panel.zoom.percent, 80)
            panel.zoom.change(None)
            self.assertEqual(panel.zoom.percent, 100)
        finally:
            window.destroy()

    def test_lock_preview_does_not_change_shortcut_trigger(self):
        import shutil
        from uok_backends import shortcut_editor, layout_preview
        if not shutil.which("xkbcomp"):
            self.skipTest("xkbcomp unavailable")
        text = layout_preview.compile_layout("es")
        window = Gtk.Window()
        panel = shortcut_editor.ShortcutPanel(window, positions={"AC01"}, functions=[],
                                             keypad=True, original_symbols=layout_preview.parse_symbols(text),
                                             original_keymap=text)
        window.add(panel)
        try:
            self.assertEqual(panel.keys["A"].get_label().splitlines()[-1], "a")
            panel.caps_preview.set_active(True)
            panel.num_preview.set_active(True)
            self.assertEqual(panel.keys["A"].get_label().splitlines()[-1], "A")
            self.assertEqual(panel.keys["KP7"].get_label().splitlines()[-1], "7")
            self.assertEqual(panel.physical("KP7"), "Ctrl+KP7")
            self.assertEqual(panel.data["rules"], {})
        finally:
            window.destroy()
