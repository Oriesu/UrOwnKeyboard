import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from uok_backends import user_xkb

SOURCE = '''default partial alphanumeric_keys
xkb_symbols "basic" {
    include "us(dvorak)"
    include "level3(ralt_switch)"
    key <AB01> { [ quotedbl, apostrophe, grave, U201C ] };
    key <AB02> { [ q, Q, questiondown, U2200 ] };
    key <AB03> { [ j, J, exclamdown, U2203 ] };
    key <AB04> { [ k, K, U00B1, U03BA ] };
};'''


class ShortcutPublicationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        self.root = home / ".config/xkb"
        source = home / "original"
        source.write_text(SOURCE)
        self.original = source
        self.profile = {"id": "ctrl_probe", "name": "Ctrl probe", "xkb_file": str(source),
                        "shortcut_probe": "ctrl-v1"}
        self.sid = "uok_ctrl_probe"
        self.target = self.root / "symbols" / self.sid
        self.types = self.root / "types" / self.sid
        self.rules = self.root / "rules/evdev.post"
        self.registry = self.root / "rules/evdev.xml"
        self.addCleanup(patch.stopall)
        patch("pathlib.Path.home", return_value=home).start()
        patch.dict("os.environ", {"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config")}).start()
        self.real_compile = user_xkb._compile_probe
        self.compile = patch.object(user_xkb, "_compile_probe").start()

    def test_publish_unpublish_preserves_original_and_other_layout(self):
        other = {"id": "other_test", "name": "Other", "xkb_file": str(self.original)}
        with patch.object(user_xkb, "validate"), patch.object(user_xkb, "validate_live"):
            user_xkb.publish(other)
        xml = self.registry.read_bytes()
        self.assertEqual(user_xkb.publish(self.profile), self.sid)
        self.assertEqual(user_xkb.published_source_id(self.profile), self.sid)
        self.assertIn(b"UOK_PROBE_CTRL_ALPHA", self.target.read_bytes())
        self.assertTrue(self.types.exists())
        self.assertTrue(self.rules.exists())
        self.assertEqual(user_xkb.publish(self.profile), self.sid)
        user_xkb.unpublish(self.profile, [])
        self.assertEqual(self.registry.read_bytes(), xml)
        self.assertEqual(user_xkb.published_source_id(other), "uok_other_test")
        self.assertFalse(any(p.exists() for p in (self.target, self.types, self.rules)))
        self.assertEqual(self.original.read_text(), SOURCE)

    def test_foreign_rules_are_never_overwritten(self):
        self.rules.parent.mkdir(parents=True)
        self.rules.write_text("foreign rules")
        with self.assertRaises(user_xkb.PublicationError):
            user_xkb.publish(self.profile)
        self.assertEqual(self.rules.read_text(), "foreign rules")
        self.assertFalse(self.target.exists())

    def test_foreign_types_are_never_overwritten(self):
        self.types.parent.mkdir(parents=True)
        self.types.write_text("foreign types")
        with self.assertRaises(user_xkb.PublicationError):
            user_xkb.publish(self.profile)
        self.assertEqual(self.types.read_text(), "foreign types")
        self.assertFalse(self.rules.exists())

    def test_live_failure_reverts_all_probe_files(self):
        self.compile.side_effect = [None, user_xkb.PublicationError("live failed")]
        with self.assertRaises(user_xkb.PublicationError):
            user_xkb.publish(self.profile)
        self.assertFalse(any(p.exists() for p in (self.target, self.types, self.rules, self.registry)))

    def test_configured_source_and_changed_aux_protected(self):
        user_xkb.publish(self.profile)
        with self.assertRaises(user_xkb.PublicationError):
            user_xkb.unpublish(self.profile, [("xkb", self.sid)])
        self.rules.write_text("externally changed")
        with self.assertRaises(user_xkb.PublicationError):
            user_xkb.unpublish(self.profile, [])
        with self.assertRaises(user_xkb.PublicationError):
            user_xkb.published_source_id(self.profile)
        self.assertTrue(self.target.exists())
        self.assertEqual(self.rules.read_text(), "externally changed")

    def test_probe_id_reserved(self):
        profile = dict(self.profile)
        del profile["shortcut_probe"]
        with self.assertRaises(user_xkb.PublicationError):
            user_xkb.publish(profile)

    def test_symlink_types_directory_refused(self):
        self.root.mkdir(parents=True)
        outside = self.root.parent / "outside"
        outside.mkdir()
        (self.root / "types").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(user_xkb.PublicationError):
            user_xkb.publish(self.profile)
        self.assertEqual(list(outside.iterdir()), [])

    def test_foreign_rules_do_not_block_deleting_unpublished_profile(self):
        self.rules.parent.mkdir(parents=True)
        self.rules.write_text("foreign rules")
        self.assertFalse(user_xkb.publication_exists(self.profile))

    def test_unpublish_failure_restores_removed_files(self):
        user_xkb.publish(self.profile)
        before = {path: path.read_bytes() for path in (self.registry, self.target, self.types, self.rules)}
        original_unlink = Path.unlink
        def fail_rules(path, *args, **kwargs):
            if path == self.rules:
                raise OSError("permission denied")
            return original_unlink(path, *args, **kwargs)
        with patch.object(Path, "unlink", fail_rules):
            with self.assertRaises(OSError):
                user_xkb.unpublish(self.profile, [])
        self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_real_compilation_of_published_probe(self):
        if not shutil.which("xkbcli"):
            self.skipTest("xkbcli unavailable")
        result = subprocess.run(["xkbcli", "--version"], capture_output=True, text=True)
        version = re.search(r"(\d+)\.(\d+)", result.stdout)
        if not version or tuple(map(int, version.groups())) < (1, 13):
            self.skipTest("requires xkbcli >= 1.13")
        self.compile.side_effect = self.real_compile
        self.assertEqual(user_xkb.publish(self.profile), self.sid)
        self.assertEqual(user_xkb.published_source_id(self.profile), self.sid)
        user_xkb.unpublish(self.profile, [])
        self.assertFalse(self.target.exists())
