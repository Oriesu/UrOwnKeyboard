import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from uok_backends import user_xkb, layout_preview
from test_ctrl_shortcuts import has_modern_xkbcli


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
        patch.dict("os.environ", {"HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / ".config")}).start()
        self.real_validate = user_xkb.validate
        self.real_validate_live = user_xkb.validate_live
        self.validate = patch.object(user_xkb, "validate").start()
        self.validate_live = patch.object(user_xkb, "validate_live").start()

    def test_publish_idempotent_and_unpublish(self):
        self.assertEqual(user_xkb.publish(self.profile), self.sid)
        xml = self.registry.read_bytes()
        self.assertIn(b"Test &amp; UOK", xml)
        self.assertTrue(user_xkb.publication_exists(self.profile))
        self.assertEqual(user_xkb.published_source_id(self.profile), self.sid)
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

    def test_failed_live_compile_rolls_back_both_files(self):
        self.validate_live.side_effect = user_xkb.PublicationError("failed")
        with self.assertRaises(user_xkb.PublicationError):
            user_xkb.publish(self.profile)
        self.assertFalse(self.registry.exists())
        self.assertFalse(self.target.exists())

    def test_two_publications_preserve_other_entries(self):
        user_xkb.publish(self.profile)
        other = dict(self.profile, id="test_uxkb_92", name="Other")
        other_id = user_xkb.publish(other)
        user_xkb.unpublish(self.profile, [])
        self.assertEqual(user_xkb.published_source_id(other), other_id)
        self.assertFalse(self.target.exists())

    @unittest.skipUnless(shutil.which("xkbcli"), "xkbcli not installed")
    def test_real_xkbcli_compiles_before_and_after_publication(self):
        self.validate.side_effect = self.real_validate
        self.validate_live.side_effect = self.real_validate_live
        self.assertEqual(user_xkb.publish(self.profile), self.sid)
        self.assertTrue(self.target.exists())


    @unittest.skipUnless(has_modern_xkbcli(), "modern xkbcli required")
    def test_native_keypad_type_publication_and_repair(self):
        self.validate.side_effect = self.real_validate
        self.validate_live.side_effect = self.real_validate_live
        declaration = layout_preview.keypad_declaration("KP7", ["KP_Home", "KP_7", "a", "A"])
        self.original.write_text('default xkb_symbols "basic" { include "es" ' + declaration + ' };')
        self.assertEqual(user_xkb.publish(self.profile), self.sid)
        types = self.root / "types" / self.sid
        self.assertTrue(types.exists())
        self.assertEqual(user_xkb.published_source_id(self.profile), self.sid)
        types.unlink()
        self.target.write_bytes(b"damaged")
        user_xkb.repair(self.profile, guard=lambda entries: None)
        self.assertEqual(user_xkb.published_source_id(self.profile), self.sid)
        user_xkb.unpublish(self.profile, [])
        self.assertFalse(types.exists())
