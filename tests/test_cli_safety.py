import runpy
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
        }):
            with self.assertRaises(SystemExit):
                self.cli["cmd_delete"](SimpleNamespace(profile="test"))
        cleanup.assert_called_once_with(profile)
        delete.assert_not_called()

    def test_cleanup_refuses_mutation(self):
        remove = Mock()
        with patch.dict(self.cli, {
            "_uok_cleanup_wayland_candidates": lambda: (["uok_test"], {"uok_test": ["legacy"]}),
            "remove_gnome_source": remove,
            "remove_system_layouts": remove,
        }):
            self.cli["cmd_cleanup_wayland"](SimpleNamespace(dry_run=True, yes=True))
            with self.assertRaises(SystemExit):
                self.cli["cmd_cleanup_wayland"](SimpleNamespace(dry_run=False, yes=True))
        remove.assert_not_called()

    def test_doctor_repair_disabled(self):
        repair = Mock()
        with patch.dict(self.cli, {"_uok_repair_xkb_registry": repair}):
            with self.assertRaises(SystemExit):
                self.cli["cmd_doctor"](SimpleNamespace(repair=True))
        repair.assert_not_called()
