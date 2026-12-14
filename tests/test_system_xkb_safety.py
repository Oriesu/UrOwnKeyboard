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

    def test_existing_global_registration_does_not_bypass_block(self):
        (self.symbols / "test").write_text(self.local.read_text())
        self.rules.write_text("<!-- UOK layout: test --><name>test</name><!-- /UOK layout: test -->")
        self.assertFalse(xkb.install_profile_as_system_layout(self.profile).ok)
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

    def test_exact_gnome_reference_blocks_delete(self):
        self.run.return_value = subprocess.CompletedProcess([], 0, "[('xkb', 'test')]", "")
        self.assertFalse(xkb.remove_profile_system_layout(self.profile).ok)
        self.assertEqual(self.run.call_count, 1)

    def test_no_historical_aliases_are_inferred(self):
        self.assertEqual(xkb.profile_system_xkb_ids(self.profile), ["test"])
        self.assertEqual(xkb.profile_system_xkb_ids({"id": "test", "system_xkb_id": "explicit"}), ["explicit", "test"])
        self.run.return_value = subprocess.CompletedProcess([], 0, "[('xkb', 'uok_other')]", "")
        self.assertTrue(xkb.remove_profile_system_layout(self.profile).ok)

    def test_dangling_canonical_user_reference_blocks_local_delete(self):
        self.run.return_value = subprocess.CompletedProcess([], 0, "[('xkb', 'uok_test')]", "")
        self.assertFalse(xkb.remove_profile_system_layout(self.profile).ok)

    def test_local_probe_does_not_adopt_same_named_global_symbols(self):
        profile = {"id": "layers_probe", "type": "imported-profile",
                   "shortcut_probe": "layers-v1"}
        native = self.symbols / "layers_probe"
        native.write_text("unowned global symbols")
        self.run.return_value = subprocess.CompletedProcess([], 0, "[('xkb', 'es')]", "")
        with patch("uok_backends.user_xkb.publication_exists", return_value=False):
            self.assertTrue(xkb.remove_profile_system_layout(profile).ok)
        self.assertEqual(native.read_text(), "unowned global symbols")

    def test_local_probe_keeps_marked_legacy_registration(self):
        profile = {"id": "layers_probe", "type": "imported-profile",
                   "shortcut_probe": "layers-v1"}
        self.rules.write_text("<!-- UOK layout: layers_probe -->")
        with patch("uok_backends.user_xkb.publication_exists", return_value=False):
            self.assertFalse(xkb.remove_profile_system_layout(profile).ok)
        self.run.assert_not_called()

    def test_local_probe_checks_publication_and_both_source_ids(self):
        profile = {"id": "layers_probe", "type": "imported-profile",
                   "shortcut_probe": "layers-v1"}
        with patch("uok_backends.user_xkb.publication_exists", return_value=True):
            self.assertFalse(xkb.remove_profile_system_layout(profile).ok)
        with patch("uok_backends.user_xkb.publication_exists", return_value=False):
            for sid in ("layers_probe", "uok_layers_probe", "uok_layers_probe+basic"):
                self.run.return_value = subprocess.CompletedProcess([], 0, repr([("xkb", sid)]), "")
                self.assertFalse(xkb.remove_profile_system_layout(profile).ok)

    def test_probe_with_legacy_metadata_still_checks_global_resources(self):
        profile = {"id": "layers_probe", "type": "imported-profile",
                   "shortcut_probe": "layers-v1", "system_xkb_id": "layers_probe"}
        (self.symbols / "layers_probe").write_text("legacy")
        self.assertFalse(xkb.remove_profile_system_layout(profile).ok)
        self.run.assert_not_called()

    def test_global_resource_blocks_before_gnome_mutation(self):
        (self.symbols / "test").write_text("registered")
        self.assertFalse(xkb.remove_profile_system_layout(self.profile).ok)
        self.run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
