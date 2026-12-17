import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from uok_backends import profile_health as health, user_xkb


class ProfileHealthTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        home = Path(temp.name)
        self.root = home / "xkb"
        self.profiles = home / "profiles"
        self.profiles.mkdir()
        (self.root / "symbols").mkdir(parents=True)
        (self.root / "rules").mkdir()
        self.sid = "uok_test"
        self.symbols = self.root / "symbols" / self.sid
        self.symbols.write_bytes(b"test symbols")
        self.registry = self.root / "rules/evdev.xml"
        self.entries = {self.sid: ("Test", user_xkb.digest(self.symbols.read_bytes()))}
        self.registry.write_bytes(user_xkb.registry_bytes(self.entries))
        self.native = [("xkb", "es")]
        for obj, name, value in ((user_xkb, "user_root", self.root),
                                 (health, "is_gnome_wayland", True),
                                 (health.system, "strict_gnome_sources", self.native),
                                 (health.gnome_wayland, "current_source", self.native[0]),
                                 (health.gnome_wayland, "has_input_source", False)):
            p = patch.object(obj, name, return_value=value)
            p.start()
            self.addCleanup(p.stop)

    def state(self, sources=None):
        return {state for _, state, _ in health.audit(self.profiles, sources)}

    def profile(self, name="test.json"):
        (self.profiles / name).write_text(json.dumps({"id": "test", "xkb_file": str(self.symbols)}))

    def test_explicit_intact_orphan_removal_preserves_other_entries(self):
        other = self.root / "symbols/uok_other"
        other.write_bytes(b"other")
        self.entries["uok_other"] = ("Other", user_xkb.digest(other.read_bytes()))
        self.registry.write_bytes(user_xkb.registry_bytes(self.entries))
        self.assertIn("orphan", self.state(self.native))
        self.assertEqual(health.unpublish_orphan(self.profiles, self.sid), self.sid)
        self.assertFalse(self.symbols.exists())
        self.assertEqual(other.read_bytes(), b"other")
        self.assertEqual(set(user_xkb.read_registry(self.registry)[0]), {"uok_other"})

    def test_configured_variants_never_removed(self):
        native = self.native + [("xkb", self.sid + "+basic")]
        self.assertIn("orphan-configured", self.state(native))
        with patch.object(health.system, "strict_gnome_sources", return_value=native):
            with self.assertRaises(user_xkb.PublicationError):
                health.unpublish_orphan(self.profiles, self.sid)
        self.assertTrue(self.symbols.exists())

    def test_corrupt_profile_blocks_removal(self):
        (self.profiles / "broken.json").write_text("{")
        self.assertEqual(self.state(self.native), {"invalid-record", "possible-orphan"})
        with self.assertRaises(user_xkb.PublicationError):
            health.unpublish_orphan(self.profiles, self.sid)
        self.assertTrue(self.registry.exists())

    def test_existing_or_duplicate_profiles_are_not_orphans(self):
        self.profile()
        self.assertEqual(self.state(self.native), {"published"})
        self.profile("duplicate.json")
        self.assertEqual(self.state(self.native), {"duplicate-record"})
        with self.assertRaises(user_xkb.PublicationError):
            health.unpublish_orphan(self.profiles, self.sid)

    def test_modified_symbols_and_foreign_registry_preserved(self):
        self.symbols.write_bytes(b"modified")
        self.assertIn("damaged-publication", self.state(self.native))
        with self.assertRaises(user_xkb.PublicationError):
            health.unpublish_orphan(self.profiles, self.sid)
        self.registry.write_text("<xkbConfigRegistry/>")
        self.assertIn("unknown", self.state(self.native))
        with self.assertRaises(user_xkb.PublicationError):
            health.unpublish_orphan(self.profiles, self.sid)
        self.assertEqual(self.symbols.read_bytes(), b"modified")

    def test_unknown_native_state_and_unregistered_file(self):
        self.assertEqual(self.state(), {"unknown", "possible-orphan"})
        with patch.object(health.system, "strict_gnome_sources", return_value=None):
            with self.assertRaises(user_xkb.PublicationError):
                health.unpublish_orphan(self.profiles, self.sid)
        self.registry.unlink()
        self.assertIn("unregistered-file", self.state(self.native))
        with self.assertRaises(user_xkb.PublicationError):
            health.unpublish_orphan(self.profiles, self.sid)

    def test_concurrent_profile_or_native_change_blocks_under_lock(self):
        with patch.object(health, "_records", side_effect=[({}, []), ({self.sid: [{}]}, [])]):
            with self.assertRaises(user_xkb.PublicationError):
                health.unpublish_orphan(self.profiles, self.sid)
        with patch.object(health.system, "strict_gnome_sources",
                          side_effect=[self.native, self.native + [("xkb", self.sid)]]):
            with self.assertRaises(user_xkb.PublicationError):
                health.unpublish_orphan(self.profiles, self.sid)
        self.assertTrue(self.symbols.exists())

    def test_shell_cache_or_unknown_bridge_blocks_removal(self):
        for state in (True, None):
            with patch.object(health.gnome_wayland, "has_input_source", return_value=state):
                with self.assertRaises(user_xkb.PublicationError):
                    health.unpublish_orphan(self.profiles, self.sid)
        with patch.object(health.system, "strict_gnome_sources", return_value=[("ibus", "anthy")]), \
                patch.object(health.gnome_wayland, "current_source", return_value=("ibus", "anthy")):
            with self.assertRaises(user_xkb.PublicationError):
                health.unpublish_orphan(self.profiles, self.sid)
        self.assertTrue(self.symbols.exists())

    def test_missing_original_local_and_unverified_sources(self):
        self.profile()
        self.symbols.unlink()
        self.registry.unlink()
        self.assertEqual(self.state(self.native + [("xkb", self.sid)]),
                         {"missing-original", "unverified-source"})
