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

    def repair_fixture(self):
        original = self.profiles / "original"
        original.write_bytes(b"test symbols")
        (self.profiles / "test.json").write_text(json.dumps({
            "id": "test", "name": "Test", "xkb_file": str(original)}))
        return original

    def test_repair_modified_and_missing_symbols(self):
        self.repair_fixture()
        registry = self.registry.read_bytes()
        with patch.object(user_xkb, "validate"), patch.object(user_xkb, "validate_live"):
            self.symbols.write_bytes(b"external edit")
            sid, backup = health.repair_publication(self.profiles, self.sid)
            self.assertEqual(sid, self.sid)
            self.assertEqual((backup / "symbols-uok_test").read_bytes(), b"external edit")
            self.assertEqual(self.symbols.read_bytes(), b"test symbols")
            self.assertEqual(self.registry.read_bytes(), registry)
            self.assertEqual(health.repair_publication(self.profiles, self.sid), (self.sid, None))
            self.symbols.unlink()
            health.repair_publication(self.profiles, self.sid)
            self.assertEqual(self.state(self.native), {"published"})

    def test_repair_refuses_unmatched_original_and_configured_source(self):
        original = self.repair_fixture()
        self.symbols.write_bytes(b"damaged")
        original.write_bytes(b"changed")
        with self.assertRaises(user_xkb.PublicationError):
            health.repair_publication(self.profiles, self.sid)
        original.write_bytes(b"test symbols")
        with patch.object(health.system, "strict_gnome_sources",
                          return_value=self.native + [("xkb", self.sid)]):
            with self.assertRaises(user_xkb.PublicationError):
                health.repair_publication(self.profiles, self.sid)
        self.assertEqual(self.symbols.read_bytes(), b"damaged")

    def test_repair_rolls_back_on_failed_live_validation(self):
        self.repair_fixture()
        self.symbols.write_bytes(b"damaged")
        registry = self.registry.read_bytes()
        with patch.object(user_xkb, "validate"), patch.object(
                user_xkb, "validate_live", side_effect=user_xkb.PublicationError("failed")):
            with self.assertRaisesRegex(user_xkb.PublicationError, "previous files restored"):
                health.repair_publication(self.profiles, self.sid)
        self.assertEqual(self.symbols.read_bytes(), b"damaged")
        self.assertEqual(self.registry.read_bytes(), registry)

    def test_repair_shared_types_missing_rules_and_foreign_rules(self):
        from uok_backends import keypad_types
        original = self.repair_fixture()
        data = b'default xkb_symbols "basic" { include "es" replace key <KP7> { type[Group1] = "UOK_KEYPAD_PRESERVE_V1", [ KP_Home, KP_7, a, A ] }; };'
        original.write_bytes(data)
        types = keypad_types.types_for(data)
        self.entries[self.sid] = ("Test", user_xkb.digest(data), user_xkb.digest(types))
        self.registry.write_bytes(user_xkb.registry_bytes(self.entries))
        self.symbols.unlink()
        rules = self.root / "rules/evdev.post"
        rules.write_bytes(b"foreign rules")
        with self.assertRaises(user_xkb.PublicationError):
            health.repair_publication(self.profiles, self.sid)
        self.assertEqual(rules.read_bytes(), b"foreign rules")
        rules.unlink()
        with patch.object(user_xkb, "validate"), patch.object(user_xkb, "validate_live"), patch.object(user_xkb, "_validate_native_keypad"):
            health.repair_publication(self.profiles, self.sid)
        self.assertEqual((self.root / "types" / self.sid).read_bytes(), types)
        self.assertEqual(rules.read_bytes(), user_xkb._shared_rules(self.entries))
        self.assertEqual(self.state(self.native), {"published"})
