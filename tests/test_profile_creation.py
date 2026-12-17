import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from uok_backends import profile_store, user_xkb

SOURCE = 'default xkb_symbols "basic" { include "es" };'


class ProfileCreationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.profiles = self.root / "profiles"
        self.symbols = self.root / "symbols"
        self.profiles.mkdir()
        self.symbols.mkdir()
        self.original = self.root / "original"
        self.original.write_text(SOURCE)
        self.addCleanup(patch.stopall)
        self.xkb = self.root / ".config/xkb"
        patch.object(user_xkb, "user_root", return_value=self.xkb).start()
        self.real_validate = user_xkb.validate
        self.real_live = user_xkb.validate_live
        self.validate = patch.object(user_xkb, "validate").start()
        self.validate_live = patch.object(user_xkb, "validate_live").start()

    def create(self, **kwargs):
        return profile_store.create_published_profile("Nuevo", self.original,
            self.profiles, self.symbols, **kwargs)

    def test_creation_publishes_without_activating_or_changing_source(self):
        with patch("uok_backends.system_xkb_install.strict_gnome_sources", side_effect=AssertionError):
            profile, sid = self.create()
        self.assertEqual(sid, "uok_nuevo")
        self.assertEqual(user_xkb.published_source_id(profile), sid)
        self.assertEqual(json.loads((self.profiles / "nuevo.json").read_text()), profile)
        self.assertEqual((self.symbols / "nuevo").read_text(), SOURCE)
        self.assertEqual(self.original.read_text(), SOURCE)

    def test_failed_publication_removes_only_new_files(self):
        other = self.symbols / "other"
        other.write_text("foreign")
        with patch.object(user_xkb, "validate_live", side_effect=user_xkb.PublicationError("failure")):
            with self.assertRaises(user_xkb.PublicationError):
                self.create()
        self.assertFalse((self.symbols / "nuevo").exists())
        self.assertFalse((self.profiles / "nuevo.json").exists())
        self.assertEqual(other.read_text(), "foreign")
        self.assertFalse(user_xkb.publication_exists({"id": "nuevo"}))

    def test_existing_publication_not_adopted(self):
        user_xkb.publish({"id": "nuevo", "xkb_file": str(self.original), "name": "Orphan"})
        before = (self.xkb / "symbols/uok_nuevo").read_bytes()
        with self.assertRaisesRegex(user_xkb.PublicationError, "Existing publication"):
            self.create()
        self.assertEqual((self.xkb / "symbols/uok_nuevo").read_bytes(), before)
        self.assertFalse(list(self.profiles.iterdir()))

    def test_publish_new_rejects_existing_under_lock(self):
        profile, _ = self.create()
        with self.assertRaisesRegex(user_xkb.PublicationError, "Existing publication"):
            user_xkb.publish(profile, new=True)

    def test_dangling_symlink_not_overwritten(self):
        target = self.symbols / "nuevo"
        target.symlink_to(self.root / "missing")
        profile, sid = self.create()
        self.assertEqual(sid, "uok_nuevo_2")
        self.assertTrue(target.is_symlink())
        self.assertEqual(profile["id"], "nuevo_2")

    @unittest.skipUnless(shutil.which("xkbcli"), "xkbcli not installed")
    def test_creation_real_xkbcli(self):
        self.validate.side_effect = self.real_validate
        self.validate_live.side_effect = self.real_live
        with patch("pathlib.Path.home", return_value=self.root), \
             patch.dict("os.environ", {"HOME": str(self.root), "XDG_CONFIG_HOME": str(self.root / ".config")}):
            profile, sid = self.create()
            self.assertEqual(user_xkb.published_source_id(profile), sid)

    @unittest.skipUnless(shutil.which("xkbcomp"), "xkbcomp not installed")
    def test_duplicate_checks_effective_layout_and_shortcuts(self):
        from uok_backends import bindings
        empty = bindings.decode({"version": 2, "reference": "original", "rules": {}})
        rule = bindings.decode({"version": 2, "reference": "original",
                                "rules": {"Ctrl+H": "Ctrl+Z"}})
        def validate(name, profiles=(), native=(), shortcuts=None):
            profile_store.validate_new_configuration(name, self.original, profiles, native, shortcuts)
        validate("Nuevo")  # installed catalogue is not the configured source list
        with self.assertRaisesRegex(ValueError, "añadida al sistema"):
            validate("Nuevo", native=[("xkb", "es")], shortcuts=empty)
        validate("Nuevo", native=[("xkb", "es")], shortcuts=rule)
        with self.assertRaisesRegex(ValueError, "nombre"):
            validate("Español", native=[("xkb", "es")], shortcuts=rule)
        profile, _ = self.create()
        self.original.write_text('default xkb_symbols "basic" { include "es" name[Group1] = "Otro"; };')
        with self.assertRaisesRegex(ValueError, "misma distribución y los mismos atajos.*nuevo"):
            validate("Otro", profiles=[profile])
        with self.assertRaisesRegex(ValueError, "nombre"):
            validate("Nuevo", profiles=[profile], shortcuts=rule)
        profile_store.validate_new_configuration("Nuevo", self.original, [profile], [],
                                                 empty, exclude_id=profile["id"])
        validate("Otro", profiles=[profile], shortcuts=rule)
        self.original.write_text('default xkb_symbols "basic" { include "de" };')
        validate("Otro", profiles=[profile])

    @unittest.skipUnless(shutil.which("xkbcomp"), "xkbcomp not installed")
    def test_removed_profile_does_not_block_recreation(self):
        from uok_backends import profile_removal
        profile, _ = self.create()
        user_xkb.unpublish(profile, [])
        record = profile_store.find_profile("nuevo", self.profiles)
        profile_removal.remove_local_profile(record, self.profiles, self.symbols)
        self.assertFalse(profile_store.load_profiles(self.profiles))
        self.assertFalse((self.symbols / "nuevo").exists())
        profile_store.validate_new_configuration("Nuevo", self.original,
            profile_store.load_profiles(self.profiles), [], None)
        new, _ = self.create()
        self.assertEqual(new["id"], "nuevo")
