import runpy
import io
import json
from contextlib import redirect_stdout
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from uok_backends.result import ActivationResult


class CliSafetyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        repo = Path(__file__).resolve().parents[1]
        with patch("pathlib.Path.home", return_value=self.home):
            self.namespace = runpy.run_path(str(repo / "uok"), run_name="uok_test")
        self.cli = self.namespace["cmd_delete"].__globals__

    def test_failed_cleanup_preserves_local_profile(self):
        profile = {"id": "test", "name": "Test", "wayland_ready": True}
        delete = Mock()
        cleanup = Mock(return_value=ActivationResult.fail("blocked"))
        with patch.dict(self.cli, {
            "find_profile": lambda _: profile,
            "is_gnome_wayland": lambda: True,
            "remove_profile_system_layout": cleanup,
            "delete_file_if_safe": delete,
        }), patch("uok_backends.user_xkb.publication_exists", return_value=False):
            with self.assertRaises(SystemExit):
                self.cli["cmd_delete"](SimpleNamespace(profile="test"))
        cleanup.assert_called_once_with(profile)
        delete.assert_not_called()

    def test_cleanup_refuses_mutation(self):
        remove = Mock()
        with patch.dict(self.cli, {
            "_uok_cleanup_wayland_candidates": lambda: (["marked"], {"marked": ["orphan"]}),
            "run_capture": remove,
        }), patch("subprocess.run", side_effect=AssertionError("unexpected external command")), patch("subprocess.Popen", side_effect=AssertionError("unexpected external process")):
            self.cli["cmd_cleanup_wayland"](SimpleNamespace(dry_run=True, yes=True))
            with self.assertRaises(SystemExit):
                self.cli["cmd_cleanup_wayland"](SimpleNamespace(dry_run=False, yes=True))
        remove.assert_not_called()


    def test_removed_cli_options_are_rejected(self):
        for args in (["doctor", "--repair"], ["cleanup-orphans"], ["cleanup-wayland", "-y"], ["open-editor"]):
            with self.subTest(args=args), patch("sys.argv", ["uok"] + args):
                with self.assertRaises(SystemExit) as exc:
                    self.cli["main"]()
                self.assertEqual(exc.exception.code, 2)

    def test_deduplication_uses_verified_publication_only(self):
        profiles = [{"id": "es"}, {"id": "custom", "system_xkb_id": "uok_custom"}]
        sources = [("xkb", "es"), ("xkb", "uok_custom")]
        with patch("uok_backends.user_xkb.published_source_id", return_value=None):
            rows, local = self.cli["profile_inventory"].split_sources(sources, profiles)
        self.assertEqual([row[2] for row in rows], ["es", "uok_custom"])
        self.assertEqual(local, profiles)

    def test_orphan_diagnostic_ignores_prefixes_and_plain_rules(self):
        registry = self.home / "evdev.xml"
        registry.write_text("<!-- UOK layout: marked -->\n<name>marked</name>\n<!-- /UOK layout: marked -->\n<name>uok_other</name>")
        with patch.dict(self.cli, {"EVDEV_XML": registry, "load_profiles": lambda: []}):
            ids, _ = self.cli["_uok_cleanup_wayland_candidates"]()
        self.assertEqual(ids, ["marked"])

    def test_list_keeps_published_profile_in_uok_section(self):
        profile = {"id": "dvorak_esprog", "name": "Dvorak esprog"}
        sources = [("xkb", "es"), ("xkb", "uok_dvorak_esprog"), ("xkb", "de")]
        output = io.StringIO()
        with patch.dict(self.cli, {"load_profiles": lambda: [profile],
                                  "current_system_sources": lambda: sources,
                                  "CURRENT_PROFILE": self.home / "missing.json"}), patch("uok_backends.user_xkb.published_source_id", return_value="uok_dvorak_esprog"), redirect_stdout(output):
            self.cli["cmd_list"](None)
        external, owned = output.getvalue().split("UOK profiles:")
        self.assertIn("0: es", external)
        self.assertIn("2: de", external)
        self.assertNotIn("uok_dvorak_esprog", external)
        self.assertEqual(owned.count("Dvorak esprog"), 1)
        self.assertIn("uok_dvorak_esprog", owned)

    def test_create_shortcut_probe_preserves_original_and_omits_keyd(self):
        original = self.home / "original"
        original.write_text('default partial alphanumeric_keys xkb_symbols "basic" {\n'
                            'key <AB01> { [ quotedbl, apostrophe, grave, U201C ] };\n'
                            'key <AB02> { [ q, Q, questiondown, U2200 ] };\n'
                            'key <AB03> { [ j, J, exclamdown, U2203 ] };\n'
                            'key <AB04> { [ k, K, U00B1, U03BA ] };\n};')
        before = original.read_bytes()
        profile = {"id": "test", "name": "Test", "xkb_file": str(original), "keyd_conf": "untouched.conf"}
        with patch.dict(self.cli, {"find_profile": lambda value: profile if value == "test" else None}), patch("uok_backends.user_xkb._validate_probe_stage"), patch("uok_backends.user_xkb.publish") as publish:
            self.cli["cmd_create_shortcut_probe"](SimpleNamespace(profile="test"))
            with self.assertRaises(SystemExit):
                self.cli["cmd_create_shortcut_probe"](SimpleNamespace(profile="test"))
        new = json.loads((self.cli["PROFILES"] / "ctrl_probe.json").read_text())
        self.assertEqual(new["shortcut_probe"], "ctrl-v1")
        self.assertNotIn("keyd_conf", new)
        self.assertEqual(Path(new["xkb_file"]).read_bytes(), before)
        self.assertEqual(original.read_bytes(), before)
        publish.assert_not_called()

    def test_create_layer_probe_stores_options_without_keyd(self):
        original = self.home / "original"
        original.write_text("test symbols")
        profile = {"id": "test", "name": "Test", "xkb_file": str(original), "keyd_conf": "original.conf"}
        overrides = self.home / "overrides.json"
        overrides.write_text('{"ctrl":{"AB03":["c","C"]}}')
        with patch.dict(self.cli, {"find_profile": lambda value: profile if value == "test" else None}), patch("uok_backends.shortcut_layers.prepare_probe") as prepare, patch("uok_backends.user_xkb.publish") as publish:
            self.cli["cmd_create_shortcut_probe"](SimpleNamespace(profile="test", layer_reference="qwertz", layers=["ctrl"], overrides=str(overrides)))
        options = {"reference": "qwertz", "layers": ["ctrl"], "overrides": {"ctrl": {"AB03": ["c", "C"]}}}
        prepare.assert_called_once_with("test symbols", **options)
        new = json.loads((self.cli["PROFILES"] / "layers_probe.json").read_text())
        self.assertEqual(new["shortcut_options"], options)
        self.assertEqual(new["shortcut_probe"], "layers-v1")
        self.assertNotIn("keyd_conf", new)
        self.assertEqual(original.read_text(), "test symbols")
        publish.assert_not_called()

    def test_native_activation_does_not_apply_keyd_or_save_stale_state(self):
        source = {"source_type": "xkb", "source_id": "de", "name": "German"}
        with patch.dict(self.cli, {"is_gnome_wayland": lambda: True,
                                   "activate_gnome_source_id": Mock(return_value=ActivationResult.ok_result()),
                                   "apply_keyd": Mock(side_effect=AssertionError("keyd called")),
                                   "setxkbmap_apply_source": Mock(side_effect=AssertionError("setxkbmap called"))}):
            self.cli["activate_system_source"](source)
            self.cli["activate_gnome_source_id"].assert_called_once_with("de")
        self.assertFalse(self.cli["CURRENT_PROFILE"].exists())

    def test_gnome_profile_activation_does_not_apply_keyd(self):
        profile = {"id": "test", "name": "Test", "keyd_conf": "unused.conf"}
        with patch.dict(self.cli, {"is_gnome_wayland": lambda: True,
                                   "find_profile": lambda _: profile,
                                   "activate_profile_gnome_wayland": Mock(return_value=ActivationResult.ok_result("uok_test")),
                                   "apply_keyd": Mock(side_effect=AssertionError("keyd called")),
                                   "apply_xkb": Mock(side_effect=AssertionError("XKB applied directly"))}):
            self.cli["cmd_activate"](SimpleNamespace(profile="test"))
            self.cli["activate_profile_gnome_wayland"].assert_called_once_with(profile)
        self.assertFalse(self.cli["CURRENT_PROFILE"].exists())

    def test_gnome_restore_is_non_mutating(self):
        with patch.dict(self.cli, {"is_gnome_wayland": lambda: True,
                                   "apply_keyd": Mock(side_effect=AssertionError("keyd called")),
                                   "cmd_activate": Mock(side_effect=AssertionError("activation called"))}):
            self.cli["cmd_restore"](None)
