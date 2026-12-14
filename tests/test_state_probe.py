import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from uok_backends import state_probe, user_xkb


class StateProbeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.profiles, self.symbols, self.legacy = [
            self.root / name for name in ("profiles", "symbols", "legacy")]
        for p in (self.profiles, self.symbols, self.legacy):
            p.mkdir()
        original = self.root / "original"
        original.write_bytes(b"original symbols")
        self.original = {"id": "dvorak", "name": "Dvorak",
                         "xkb_file": str(original), "keyd_conf": "not copied"}
        self.sources = [("xkb", "es"), ("xkb", "de")]
        self.published = False
        self.addCleanup(patch.stopall)
        patch.object(state_probe.system, "strict_gnome_sources",
                     side_effect=lambda: self.sources.copy()).start()
        patch.object(user_xkb, "user_root", return_value=self.root).start()
        patch.object(user_xkb, "validate").start()
        patch.object(user_xkb, "publication_exists",
                     side_effect=lambda _: self.published).start()
        patch.object(user_xkb, "published_source_id",
                     side_effect=lambda _: "uok_state_probe" if self.published else None).start()
        self.publish = patch.object(user_xkb, "publish", side_effect=self.do_publish).start()
        self.write = patch.object(state_probe.profile_removal, "_write_sources",
                                  side_effect=self.set_sources).start()

    def do_publish(self, _):
        self.published = True
        return "uok_state_probe"

    def set_sources(self, before, after):
        self.assertEqual(self.sources, before)
        self.sources = after.copy()

    def prepare(self):
        return state_probe.prepare(self.original, self.profiles, self.symbols, self.legacy)

    def test_create_without_modifying_original_or_copying_keyd(self):
        self.assertEqual(self.prepare(), "uok_state_probe")
        profile = json.loads((self.profiles / "state_probe.json").read_text())
        self.assertNotIn("keyd_conf", profile)
        self.assertEqual(Path(profile["xkb_file"]).read_bytes(), b"original symbols")
        self.assertEqual(Path(self.original["xkb_file"]).read_bytes(), b"original symbols")
        self.assertEqual(self.sources, [("xkb", "es"), ("xkb", "de"), ("xkb", "uok_state_probe")])

    def test_retry_does_not_duplicate_source(self):
        self.prepare()
        self.prepare()
        self.write.assert_called_once()

    def test_failed_publication_never_registers_source(self):
        self.publish.side_effect = user_xkb.PublicationError("failed")
        with self.assertRaises(user_xkb.PublicationError):
            self.prepare()
        self.write.assert_not_called()
        self.assertTrue((self.profiles / "state_probe.json").exists())

    def test_failed_registration_is_retryable(self):
        self.write.side_effect = user_xkb.PublicationError("failed")
        with self.assertRaises(user_xkb.PublicationError):
            self.prepare()
        self.assertTrue(self.published)
        self.write.side_effect = self.set_sources
        self.prepare()
        self.assertEqual(self.sources[-1], ("xkb", "uok_state_probe"))

    def test_foreign_profile_is_preserved(self):
        path = self.profiles / "state_probe.json"
        path.write_text('{"id":"state_probe"}')
        with self.assertRaises(user_xkb.PublicationError):
            self.prepare()
        self.assertEqual(path.read_text(), '{"id":"state_probe"}')
        self.publish.assert_not_called()

    def test_unverified_native_reference_is_not_adopted(self):
        self.sources.append(("xkb", "uok_state_probe"))
        with self.assertRaises(user_xkb.PublicationError):
            self.prepare()
        self.publish.assert_not_called()
        self.assertFalse((self.profiles / "state_probe.json").exists())
