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
