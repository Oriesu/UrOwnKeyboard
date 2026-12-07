import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from uok_backends import user_xkb


class UserXkbTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.root = self.home / ".config/xkb"
        self.original = self.home / "original"
        self.original.write_text('default partial alphanumeric_keys xkb_symbols "basic" { include "us(basic)" };')
        self.profile = {"id": "test_uxkb_91", "name": "Test & UOK", "xkb_file": str(self.original)}
        self.sid = user_xkb.source_id(self.profile)
        self.target = self.root / "symbols" / self.sid
        self.registry = self.root / "rules/evdev.xml"
        self.addCleanup(patch.stopall)
        patch("pathlib.Path.home", return_value=self.home).start()
        patch.dict("os.environ", {"XDG_CONFIG_HOME": str(self.home / ".config")}).start()
        self.validate = patch.object(user_xkb, "validate").start()

    def test_publish_idempotent_and_unpublish(self):
        self.assertEqual(user_xkb.publish(self.profile), self.sid)
        xml = self.registry.read_bytes()
        self.assertIn(b"Test &amp; UOK", xml)
        self.assertTrue(user_xkb.publication_exists(self.profile))
        user_xkb.publish(self.profile)
        self.assertEqual(self.registry.read_bytes(), xml)
        user_xkb.unpublish(self.profile, [])
        self.assertFalse(self.registry.exists())
        self.assertFalse(self.target.exists())
        self.assertTrue(self.original.exists())

    def test_preserve_foreign_registry(self):
        self.registry.parent.mkdir(parents=True)
        self.registry.write_text("<xkbConfigRegistry/>")
        with self.assertRaises(user_xkb.PublicationError):
            user_xkb.publish(self.profile)
        self.assertEqual(self.registry.read_text(), "<xkbConfigRegistry/>")
        self.assertFalse(self.target.exists())

    def test_preserve_foreign_symbols(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_text("foreign")
        with self.assertRaises(user_xkb.PublicationError):
            user_xkb.publish(self.profile)
        self.assertEqual(self.target.read_text(), "foreign")

    def test_reject_modified_symbols(self):
        user_xkb.publish(self.profile)
        self.target.write_text("edited externally")
        with self.assertRaises(user_xkb.PublicationError):
            user_xkb.unpublish(self.profile, [])
        self.assertEqual(self.target.read_text(), "edited externally")

    def test_configured_source_and_unknown_state_protected(self):
        user_xkb.publish(self.profile)
        for sources in (None, [("xkb", self.sid)], [("xkb", self.sid + "+basic")]):
            with self.assertRaises(user_xkb.PublicationError):
                user_xkb.unpublish(self.profile, sources)
        self.assertTrue(self.target.exists())

    def test_symlink_directory_protected(self):
        outside = self.home / "outside"
        outside.mkdir()
        self.root.mkdir(parents=True)
        (self.root / "symbols").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(user_xkb.PublicationError):
            user_xkb.publish(self.profile)
        self.assertEqual(list(outside.iterdir()), [])

    def test_failed_validation_does_not_publish(self):
        self.validate.side_effect = user_xkb.PublicationError("invalid")
        with self.assertRaises(user_xkb.PublicationError):
            user_xkb.publish(self.profile)
        self.assertFalse(self.target.exists())

    def test_failed_registry_write_rolls_back(self):
        real = user_xkb.atomic_write
        def fail_registry(path, data):
            if path == self.registry:
                raise OSError("disk full")
            return real(path, data)
        with patch.object(user_xkb, "atomic_write", side_effect=fail_registry):
            with self.assertRaises(OSError):
                user_xkb.publish(self.profile)
        self.assertFalse(self.target.exists())
        self.assertFalse(self.registry.exists())
