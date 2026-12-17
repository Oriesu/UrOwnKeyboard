import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from uok_backends import layout_preview, profiles
from uok_backends import user_xkb


class LayoutPreviewTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("xkbcomp"), "xkbcomp unavailable")
    def test_native_and_custom_without_display(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"DISPLAY": "", "WAYLAND_DISPLAY": ""}):
            root = Path(d)
            text = 'default partial alphanumeric_keys xkb_symbols "basic" { include "us(dvorak)" key <AC06> { [ Greek_alpha, Greek_ALPHA ] }; };'
            path = root / "custom"
            path.write_text(text)
            data = layout_preview.compile_profile({"id": "test", "xkb_file": str(path)})
            self.assertIn("Greek_alpha", data)
            self.assertIn("<AC06>", data)
            self.assertIn("<AE01>", data)
            self.assertEqual(path.read_text(), text)
            self.assertIn("ntilde", layout_preview.compile_layout("es"))

    @unittest.skipUnless(shutil.which("xkbcomp"), "xkbcomp unavailable")
    def test_edit_source_preserves_original_includes_without_self_reference(self):
        old = 'default xkb_symbols "basic" { include "es" // }\n key <AC01> { [ a,A ] }; };'
        changed = layout_preview.edit_symbols_source(old, ['override key <AC01> { [ b,B ] };'])
        self.assertIn('include "es"', changed)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "edited"
            path.write_text(changed)
            compiled = layout_preview.compile_layout("uok_preview", original=path)
            self.assertEqual(layout_preview.parse_symbols(compiled)["AC01"][:2], ["b", "B"])
        with self.assertRaisesRegex(ValueError, "sola sección"):
            layout_preview.edit_symbols_source(old + old, [])

    def test_symbols_ignore_other_groups_and_actions_and_keep_extra_levels(self):
        text = """
        key <FK01> { type="CTRL+ALT", symbols[Group1]=[F1,F1,F1,F1,XF86Switch_VT_1],
            actions[Group1]=[NoAction(), NoAction()], symbols[Group2]=[F9] };
        key <FK13> { [ XF86Tools ] };
        key <FK19> { [ NoSymbol ] };
        """
        self.assertEqual(layout_preview.parse_symbols(text), {
            "FK01": ["F1", "F1", "F1", "F1", "XF86Switch_VT_1"],
            "FK13": ["XF86Tools"], "FK19": ["NoSymbol"]})

    @unittest.skipUnless(shutil.which("xkbcomp"), "xkbcomp unavailable")
    def test_function_output_uses_xkb_type_instead_of_nominal_level(self):
        from uok_backends.shortcut_layers import Keymap
        data = layout_preview.compile_layout("es")
        try:
            with Keymap(data.encode()):
                pass
        except (OSError, ValueError):
            self.skipTest("libxkbcommon unavailable")
        symbols = layout_preview.parse_symbols(data)
        self.assertEqual(layout_preview.function_outputs(data, {"FK01"}, {"ctrl"}), {"FK01": "F1"})
        if "XF86Switch_VT_1" in symbols.get("FK01", []):
            self.assertEqual(layout_preview.function_outputs(data, {"FK01"}, {"ctrl", "alt"}),
                             {"FK01": "XF86Switch_VT_1"})
        if symbols.get("FK13") == ["XF86Tools"]:
            self.assertEqual(layout_preview.function_outputs(data, {"FK13"}, {"ctrl", "shift"}),
                             {"FK13": "XF86Tools"})
        missing = layout_preview.function_outputs(data, {"NOT_A_KEY"}, {"ctrl"})
        self.assertEqual(missing, {"NOT_A_KEY": "NoSymbol"})

    @unittest.skipUnless(shutil.which("xkbcomp"), "xkbcomp unavailable")
    def test_actual_lock_and_keypad_outputs(self):
        import ctypes.util
        if not ctypes.util.find_library("xkbcommon"):
            self.skipTest("libxkbcommon unavailable")
        text = layout_preview.compile_layout("es")
        codes = {"AC01", "KP7"}
        def sample(mods=(), **locks):
            return layout_preview.key_outputs(text, codes, mods, **locks)
        self.assertEqual(sample(), {"AC01": "a", "KP7": "KP_Home"})
        self.assertEqual(sample(caps_lock=True, num_lock=True),
                         {"AC01": "A", "KP7": "KP_7"})
        shifted = sample({"shift"}, caps_lock=True, num_lock=True)
        self.assertEqual(shifted["AC01"], "a")
        # xkeyboard-config/libxkbcommon releases differ in whether Shift
        # cancels NumLock for keypad types. Both are legitimate native
        # configurations; UOK must not force one policy on the desktop.
        self.assertIn(shifted["KP7"], {"KP_Home", "KP_7"})
        self.assertEqual(layout_preview.compact_symbol("KP_7"), "7")
        self.assertEqual(layout_preview.compact_symbol("KP_Home"), "Home")

    @unittest.skipUnless(shutil.which("xkbcomp"), "xkbcomp unavailable")
    def test_keypad_altgr_character_levels_with_both_numlock_states(self):
        import ctypes.util
        if not ctypes.util.find_library("xkbcommon"):
            self.skipTest("libxkbcommon unavailable")
        for code, values in (("KP7", ["KP_Home", "KP_7", "U2264", "U2265"]),
                             ("KPDL", ["KP_Delete", "KP_Decimal", "a", "A"]),
                             ("KPEN", ["KP_Enter", "NoSymbol", "a", "A"]),
                             ("KPAD", ["KP_Add", "KP_Add", "a", "A"])):
            with self.subTest(code=code):
                source = ('default xkb_symbols "basic" { include "es" ' +
                          layout_preview.keypad_declaration(code, values) + ' };')
                layout_preview.verify_keypad_edit(source, code, values)
        # A map without physical AltGr must not be reported as working.
        source = ('default xkb_symbols "basic" { include "us" ' +
                  layout_preview.keypad_declaration("KP7", ["KP_Home", "KP_7", "a", "A"]) + ' };')
        with self.assertRaisesRegex(ValueError, "no aplica"):
            layout_preview.verify_keypad_edit(source, "KP7", ["KP_Home", "KP_7", "a", "A"])

    @unittest.skipUnless(shutil.which("xkbcomp"), "xkbcomp unavailable")
    def test_shortcut_preview_distinguishes_reference_and_draft(self):
        import ctypes.util
        from uok_backends import bindings as b
        if not ctypes.util.find_library("xkbcommon"):
            self.skipTest("libxkbcommon unavailable")
        text = layout_preview.compile_layout("us(dvorak)")
        # Use the actual persisted form rather than action names.
        data = b.decode({"version": 2, "reference": "qwerty", "rules": {
            "Ctrl+H": "Ctrl+Z", "Ctrl+F1": "Ctrl+F2"}})
        _, drafts = b.split_rules(data)
        names = {"H": "AC06", "S": "AC02", "F1": "FK01", "KP7": "KP7"}
        symbols = layout_preview.parse_symbols(text)
        result = layout_preview.shortcut_previews(data, text, names, symbols, ["ctrl"],
                                                  caps_lock=True, num_lock=True, drafts=drafts)
        self.assertEqual(result["H"]["original"], "D")
        self.assertTrue(result["H"]["original_verified"])
        self.assertEqual((result["H"]["output"], result["H"]["kind"]), ("Z", "remap"))
        self.assertEqual(result["S"]["kind"], "reference")
        self.assertEqual(result["S"]["output"], "S")
        self.assertEqual(result["F1"]["kind"], "draft")
        self.assertEqual(result["KP7"]["output"], "KP_7")
        self.assertEqual(result["KP7"]["source"], "Ctrl+KP7")
        fallback = layout_preview.shortcut_previews(data, "", names, symbols, [])
        self.assertFalse(fallback["H"]["original_verified"])
        self.assertEqual(fallback["H"]["kind"], "original")

    @unittest.skipUnless(shutil.which("xkbcomp"), "xkbcomp unavailable")
    def test_keypad_reference_preview_does_not_hide_decimal_difference(self):
        import ctypes.util
        if not ctypes.util.find_library("xkbcommon"):
            self.skipTest("libxkbcommon unavailable")
        text = layout_preview.compile_layout("us")
        data = {"version": 2, "reference": "qwertz", "rules": {}}
        names = {"KPDL": "KPDL"}
        result = layout_preview.shortcut_previews(data, text, names,
            layout_preview.parse_symbols(text), ["ctrl"], num_lock=True)["KPDL"]
        self.assertEqual(result["original"], "KP_Decimal")
        self.assertEqual(result["output"], "KP_Separator")
        self.assertEqual(result["kind"], "reference")

    @unittest.skipUnless(shutil.which("xkbcomp"), "xkbcomp unavailable")
    def test_native_special_edit_is_checked_against_inet(self):
        from uok_backends import physical_keys as k
        symbols = layout_preview.parse_symbols(layout_preview.compile_layout("es"))
        wanted = ["F35", "NoSymbol", "NoSymbol", "NoSymbol"]
        def source(code):
            return ('default xkb_symbols "basic" { include "es" '
                    'key <' + code + '> { [ F35, NoSymbol, NoSymbol, NoSymbol ] }; };')
        candidates = {"FK01", "FK19", "FK13", "FK22", "I179"}
        editable = k.native_special_editability(candidates)
        if editable is None:
            self.skipTest("libxkbcommon unavailable")
        displayed = {item[0] for item in k.function_row(candidates, symbols=symbols)}
        if symbols.get("FK22") == ["XF86TouchpadOn"]:
            self.assertNotIn("FK22", displayed)
        if "FK19" in editable:
            self.assertIn("FK19", displayed)
            layout_preview.verify_special_edit(source("FK19"), "FK19", wanted, symbols.get("FK19", ()))
        if symbols.get("FK13") == ["XF86Tools"]:
            self.assertNotIn("FK13", editable)
            self.assertNotIn("FK13", displayed)
            with self.assertRaisesRegex(ValueError, "no conserva"):
                layout_preview.verify_special_edit(source("FK13"), "FK13", wanted, symbols.get("FK13", ()))

    def test_invalid_include_rejected_before_compilation(self):
        with patch.object(layout_preview.subprocess, "run") as run:
            with self.assertRaises(ValueError):
                layout_preview.compile_layout('es+evil"')
            run.assert_not_called()

    def test_viewer_dispatches_own_profile_without_gkbd(self):
        with patch.object(profiles, "_APP", None), \
             patch.object(profiles, "get_current_profile", return_value={"type": "imported-profile", "id": "own"}), \
             patch.object(profiles.subprocess, "Popen") as launch:
            profiles.mostrar_distribucion_actual(None)
        self.assertIn("--view-profile", launch.call_args.args[0])
        self.assertEqual(launch.call_args.args[0][-1], "own")

    def test_full_configuration_launches_only_one_visual_window(self):
        with patch.object(profiles, "_APP", None), \
             patch.object(profiles, "mostrar_texto") as show, \
             patch.object(profiles, "mostrar_distribucion_actual") as view, \
             patch.object(profiles.subprocess, "Popen") as launch:
            profiles.mostrar_configuracion_completa(None)
        show.assert_not_called()
        view.assert_not_called()
        launch.assert_called_once()
        self.assertEqual(launch.call_args.args[0][-1], "--view-current")

    @unittest.skipUnless(shutil.which("xkbcomp"), "xkbcomp unavailable")
    def test_jis_missing_reference_position_displays_original(self):
        text = layout_preview.compile_layout("jp")
        data = {"version": 2, "reference": "qwerty", "rules": {}}
        result = layout_preview.shortcut_previews(data, text, {"AE13": "AE13"},
                        layout_preview.parse_symbols(text), ["ctrl"])["AE13"]
        self.assertEqual(result["original"], "backslash")
        self.assertEqual(result["output"], "backslash")
        self.assertEqual(result["kind"], "fallback")
