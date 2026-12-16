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

    def test_full_report_launches_visual_preview(self):
        with patch.object(profiles, "full_configuration_text", return_value="report"), \
             patch.object(profiles, "mostrar_texto") as show, \
             patch.object(profiles, "mostrar_distribucion_actual") as view:
            profiles.mostrar_configuracion_completa(None)
        show.assert_called_once_with("Full configuration", "report")
        view.assert_called_once_with(None)
