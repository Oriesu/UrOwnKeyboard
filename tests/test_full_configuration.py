import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uok_backends import profiles, user_xkb, gnome_wayland, manual_shortcuts


class FullConfigurationTests(unittest.TestCase):
    def test_all_profiles_and_native_publication_without_xwayland(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "symbols").mkdir()
            original = root / "original"
            original.write_text("original symbols")
            published = root / "symbols/uok_test"
            published.write_text(manual_shortcuts.PLAN_HEADER +
                                 '{"source":"uok_test","token":"abc","groups":{}}\n'
                                 'generated shortcut symbols')
            items = [{"id": "test", "name": "Custom", "xkb_file": str(original),
                      "shortcuts": {"reference": "de", "bindings": ["configured"]},
                      "shortcut_drafts": ["draft"]},
                     {"id": "second", "name": "Another distribution"}]
            with patch.object(profiles, "load_profiles", return_value=items), \
                 patch.object(profiles, "is_gnome_wayland", return_value=True), \
                 patch.object(gnome_wayland, "current_source", return_value=("xkb", "uok_test")), \
                 patch.object(gnome_wayland, "shortcut_token", return_value="abc"), \
                 patch.object(user_xkb, "published_source_id", side_effect=["uok_test", None]), \
                 patch.object(user_xkb, "shortcut_token", return_value="abc"), \
                 patch.object(user_xkb, "user_root", return_value=root), \
                 patch.object(profiles, "sh", create=True) as shell:
                report = profiles.full_configuration_text()
            shell.assert_not_called()
            self.assertNotIn("keyd", report.lower())
            for value in ("Custom (test) [active]", "Another distribution", "original symbols",
                          "generated shortcut symbols", "Loaded; matches saved configuration",
                          '"reference": "de"', "local simulation only", "Report format: UOK v2"):
                self.assertIn(value, report)

    def test_unknown_native_source_does_not_claim_active(self):
        with patch.object(profiles, "load_profiles", return_value=[{"id": "a"}]), \
             patch.object(profiles, "is_gnome_wayland", return_value=True), \
             patch.object(gnome_wayland, "current_source", return_value=None), \
             patch.object(user_xkb, "published_source_id", return_value=None):
            report = profiles.full_configuration_text()
        self.assertIn("Unknown (bridge unavailable)", report)
        self.assertNotIn("[active]", report)
