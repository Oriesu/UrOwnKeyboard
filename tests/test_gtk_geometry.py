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

    def test_editor_panel_and_profile_viewer_share_actual_widgets(self):
        import importlib.util
        import tempfile
        from pathlib import Path
        from contextlib import ExitStack
        from uok_backends import layout_preview, profile_store, user_xkb
        spec = importlib.util.spec_from_file_location("uok_layout_editor_test",
                     Path(__file__).resolve().parents[1] / "uok-layout-editor.py")
        editor = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(editor)
        text = layout_preview.compile_layout("es")
        hardware = physical_keys.ISO_POSITIONS | {"AE13", "AB11"} | physical_keys.KEYPAD_CODES
        hardware |= {f"FK{i:02}" for i in range(1, 25)}

        def keys(widget):
            if hasattr(widget, "uok_position"):
                return {widget.uok_position: widget}
            result = {}
            if isinstance(widget, Gtk.Container):
                for child in widget.get_children():
                    for code, key in keys(child).items():
                        self.assertNotIn(code, result, f"Duplicate widget for {code}")
                        result[code] = key
            return result

        with tempfile.TemporaryDirectory() as d, ExitStack() as stack:
            source = Path(d) / "custom"
            source.write_text('default xkb_symbols "basic" { include "us(dvorak)" };')
            profile = {"id": "custom", "name": "Custom", "type": "imported-profile", "xkb_file": str(source)}
            native = {"section": "Añadidas del sistema", "kind": "system", "source_id": "es",
                      "include": "es", "label": "Spanish"}
            owned = {"section": "UOK", "kind": "uok", "source_id": "custom",
                     "include": "custom", "label": "Custom"}
            duplicate = dict(native, source_id="uok_custom", include="uok_custom")
            for obj, name, value in [
                (editor, "current_symbols_text", text), (editor, "xkb_include_from_current", "es"),
                (editor, "load_xkb_sources", [native, owned, duplicate]),
                (editor, "uok_editor_mate_layouts_from_gsettings", []),
                (editor, "uok_editor_append_mate_system_sources", [native, owned, duplicate]),
                (physical_keys, "hardware_inventory", (hardware,)),
                (physical_keys, "session_keycodes", physical_keys.parse_keycodes(text)),
                (profile_store, "load_profiles", [profile]),
                (user_xkb, "published_source_id", "uok_custom"),
                (Gtk, "main_quit", None)]:
                stack.enter_context(patch.object(obj, name, return_value=value))
            window = editor.UokLayoutEditor()
            stack.callback(window.destroy)
            viewer = editor.build_layout_preview(text, "Spanish")
            stack.callback(viewer.destroy)
            viewer.show_all()
            while Gtk.events_pending():
                Gtk.main_iteration_do(False)
            edit_keys = keys(window.keyboard_box)
            panel_keys = keys(window.shortcut_panel.key_grid)
            view_keys = keys(viewer.keyboard_box)
            self.assertEqual(edit_keys.keys(), panel_keys.keys())
            self.assertEqual(edit_keys.keys(), view_keys.keys())
            self.assertIn("KP7", edit_keys)
            self.assertIn("FK12", edit_keys)
            self.assertNotIn("FK24", edit_keys)
            self.assertNotIn("AE13", edit_keys)
            self.assertEqual([r.uok_source_item["source_id"] for r in window.sources_list.get_children()
                              if hasattr(r, "uok_source_item")], ["custom", "es"])
            window.zoom.change(-2.5)
            self.assertIs(keys(window.keyboard_box)["AC01"], edit_keys["AC01"])
            self.assertEqual(window.shortcut_panel.zoom.percent, 100)
            viewer.zoom.change(-2.5)
            self.assertIs(keys(viewer.keyboard_box)["AC01"], view_keys["AC01"])
            self.assertEqual(viewer.zoom.percent, 97.5)
            window.keypad_toggle.set_active(False)
            self.assertNotIn("KP7", keys(window.keyboard_box))
            self.assertNotIn("KP7", keys(window.shortcut_panel.key_grid))
            viewer.keypad_toggle.set_active(False)
            self.assertNotIn("KP7", keys(viewer.keyboard_box))
            window.changes["AC01"] = ["b", "B", "NoSymbol", "NoSymbol"]
            with patch.object(editor.shortcut_editor, "message", return_value=False) as ask:
                window.select_source("custom")
                self.assertIn("distribución", ask.call_args.args[1])
                self.assertIn("AC01", window.changes)
                self.assertIsNone(window.shortcut_profile_id)
            with patch.object(editor.shortcut_editor, "message", return_value=True):
                window.select_source("custom")
            self.assertEqual(window.changes, {})
            self.assertEqual(window.shortcut_profile_id, "custom")
            self.assertEqual(window.mode, "edit")
            self.assertEqual(window.save_btn.get_label(), "Guardar configuración")
            self.assertFalse(window.save_btn.get_sensitive())
            self.assertIsNotNone(window.shortcut_panel.save_btn.get_parent())
            window.new_mode_btn.set_active(True)
            self.assertEqual(window.mode, "new")
            self.assertEqual(window.save_btn.get_label(), "Añadir configuración")
            self.assertIsNone(window.shortcut_panel.save_btn.get_parent())
            window.edit_mode_btn.set_active(True)
            self.assertEqual(window.mode, "edit")
            self.assertIsNotNone(window.shortcut_panel.save_btn.get_parent())
            self.assertEqual(window.base_symbols["AC02"][0], "o")
            self.assertEqual(window.shortcut_panel.original_symbols["AC02"][0], "o")
            self.assertEqual(keys(window.keyboard_box).keys(), keys(window.shortcut_panel.key_grid).keys())
            # Render the actual resolved custom profile (not the raw wrapper).
            with patch.object(user_xkb, "published_source_id", return_value=None):
                custom_view = editor.build_layout_preview(
                    layout_preview.compile_profile(profile, published=True), "Custom")
            stack.callback(custom_view.destroy)
            custom_view.keypad_toggle.set_active(False)
            custom_keys = keys(custom_view.keyboard_box)
            self.assertEqual(custom_keys.keys(), keys(window.keyboard_box).keys())
            self.assertIn("o", custom_keys["AC02"].get_tooltip_text())

    def test_full_configuration_details_share_keyboard_window(self):
        import importlib.util
        from pathlib import Path
        from uok_backends.configuration_view import Snapshot, Change
        from uok_backends import layout_preview
        spec = importlib.util.spec_from_file_location("uok_full_view_test",
                     Path(__file__).resolve().parents[1] / "uok-layout-editor.py")
        editor = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(editor)
        text = layout_preview.compile_layout("es")
        summary = Snapshot("Español", text, "Anthy", "QWERTY",
                           (Change("Atajo", "Ctrl+H", "Ctrl+Z", "Configurado y cargado"),), ())
        window = editor.build_layout_preview(text, "Español", summary=summary)
        try:
            self.assertIs(window.keyboard_box.get_toplevel(), window)
            self.assertIs(window.configuration_details.get_toplevel(), window)
            labels = []
            tables = []
            def inspect(widget):
                if isinstance(widget, Gtk.Label):
                    labels.append(widget.get_text())
                if isinstance(widget, Gtk.TreeView):
                    tables.append(widget)
                if isinstance(widget, Gtk.Container):
                    for child in widget.get_children():
                        inspect(child)
            inspect(window.configuration_details)
            self.assertIn("Anthy", labels)
            self.assertIn("QWERTY", labels)
            self.assertEqual(len(tables), 1)
            self.assertEqual(list(tables[0].get_model()[0]), ["Atajo", "Ctrl+H", "Ctrl+Z", "Configurado y cargado"])
        finally:
            window.destroy()

    def test_draft_persists_only_after_explicit_save(self):
        import tempfile
        import json
        from pathlib import Path
        from uok_backends import shortcut_editor, profile_store
        original_load = profile_store.load_profiles
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "example.json"
            original = {"id": "example", "name": "Example", "type": "imported-profile"}
            path.write_text(json.dumps(original))
            with patch.object(profile_store, "PROFILES", root), \
                 patch.object(profile_store, "load_profiles", side_effect=lambda: original_load(root)):
                window = Gtk.Window()
                panel = shortcut_editor.ShortcutPanel(window, original_load(root)[0],
                    positions={"AC01"}, functions=[], keypad=False, original_symbols={"AC01": ["a", "A"]})
                window.add(panel)
                try:
                    self.assertTrue(panel.apply("Super+A", "shot-area"))
                    self.assertTrue(panel.dirty)
                    self.assertEqual(json.loads(path.read_text()), original)
                    panel.save()
                    self.assertFalse(panel.dirty)
                    self.assertEqual(json.loads(path.read_text())["shortcut_drafts"],
                                     {"Super+A": "shot-area"})
                finally:
                    window.destroy()
