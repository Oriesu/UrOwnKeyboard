import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from uok_backends import system_xkb_install as xkb


class SystemXkbSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.system = self.root / "package-xkb"
        self.symbols = self.system / "symbols"
        self.symbols.mkdir(parents=True)
        self.rules = self.system / "rules" / "evdev.xml"
        self.rules.parent.mkdir()
        self.rules.write_text("<layoutList></layoutList>")
        self.local = self.root / "custom"
        self.local.write_text("custom symbols")
        self.profile = {"id": "test", "xkb_file": str(self.local)}
        self.addCleanup(patch.stopall)
        patch.object(xkb, "SYSTEM_SYMBOLS_DIR", self.symbols).start()
        patch.object(xkb, "EVDEV_XML", self.rules).start()
        self.run = patch.object(xkb, "run").start()
        self.metadata = patch.object(xkb, "update_profile_wayland_metadata").start()

    def test_new_global_install_blocked(self):
        self.assertFalse(xkb.install_profile_as_system_layout(self.profile).ok)
        self.assertEqual(list(self.symbols.iterdir()), [])
        self.assertEqual(self.rules.read_text(), "<layoutList></layoutList>")
        self.run.assert_not_called()

    def test_existing_native_layout_is_not_adopted_or_overwritten(self):
        native = self.symbols / "test"
        native.write_text("native")
        self.rules.write_text("<layoutList><name>test</name></layoutList>")
        self.assertFalse(xkb.install_profile_as_system_layout(self.profile).ok)
        self.assertFalse(xkb.remove_system_layouts(["test"]).ok)
        self.assertEqual(native.read_text(), "native")
        self.run.assert_not_called()

    def test_existing_matching_managed_layout_reused_read_only(self):
        (self.symbols / "test").write_text(self.local.read_text())
        self.rules.write_text("<!-- UOK layout: test --><name>test</name><!-- /UOK layout: test -->")
        self.assertTrue(xkb.install_profile_as_system_layout(self.profile).ok)
        self.metadata.assert_called_once()
        self.run.assert_not_called()

    def test_symlink_root_is_resolved_without_writing(self):
        alias = self.root / "xkb"
        alias.symlink_to(self.system, target_is_directory=True)
        with patch.object(xkb, "SYSTEM_SYMBOLS_DIR", alias / "symbols"), patch.object(xkb, "EVDEV_XML", alias / "rules" / "evdev.xml"):
            self.assertEqual(xkb.system_xkb_root(), self.system)
            self.assertFalse(xkb.install_profile_as_system_layout(self.profile).ok)
        self.assertTrue(alias.is_symlink())
        self.assertEqual(list(self.symbols.iterdir()), [])

    def test_unknown_gnome_state_blocks_source_update_and_delete(self):
        self.run.return_value = subprocess.CompletedProcess([], 1, "", "denied")
        self.assertFalse(xkb.ensure_gnome_source("test").ok)
        self.assertFalse(xkb.remove_profile_system_layout(self.profile).ok)
        self.assertTrue(all(call.args[0][1] == "get" for call in self.run.call_args_list))

    def test_invalid_gsettings_output_is_not_empty_state(self):
        for raw in ("", "malformed", "[('xkb',)]"):
            with self.subTest(raw=raw):
                self.run.return_value = subprocess.CompletedProcess([], 0, raw, "")
                self.assertIsNone(xkb.strict_gnome_sources())
                self.assertFalse(xkb.ensure_gnome_source("test").ok)

    def test_no_global_resources_or_gnome_refs_allows_local_delete(self):
        self.run.return_value = subprocess.CompletedProcess([], 0, "@a(ss) []", "")
        self.assertTrue(xkb.remove_profile_system_layout(self.profile).ok)
        self.assertEqual(self.run.call_count, 1)

    def test_legacy_gnome_reference_blocks_delete(self):
        self.run.return_value = subprocess.CompletedProcess([], 0, "[('xkb', 'uok_test')]", "")
        self.assertFalse(xkb.remove_profile_system_layout(self.profile).ok)
        self.assertEqual(self.run.call_count, 1)

    def test_global_resource_blocks_before_gnome_mutation(self):
        (self.symbols / "uok_test").write_text("legacy")
        self.assertFalse(xkb.remove_profile_system_layout(self.profile).ok)
        self.run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
