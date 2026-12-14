import unittest
from unittest.mock import patch
from uok_backends import profile_removal as removal
from uok_backends import user_xkb
from uok_backends.result import ActivationResult


class ProfileRemovalTests(unittest.TestCase):
    def setUp(self):
        self.profile = {"id": "test"}
        self.sid = ("xkb", "uok_test")
        self.native = ("xkb", "es")
        self.sources = [self.sid, self.native]
        self.addCleanup(patch.stopall)
        self.pub = patch.object(user_xkb, "published_source_id", return_value=self.sid[1]).start()
        self.exists = patch.object(user_xkb, "publication_exists", return_value=True).start()
        self.unpublish = patch.object(user_xkb, "unpublish", return_value=self.sid[1]).start()
        patch.object(removal, "is_gnome_wayland", return_value=True).start()
        patch.object(removal.system, "strict_gnome_sources", side_effect=lambda: self.sources.copy()).start()
        self.current = patch.object(removal.gnome_wayland, "current_source", return_value=self.sid).start()
        self.activate = patch.object(removal.gnome_wayland, "activate_source", return_value=ActivationResult.ok_result()).start()
        self.write = patch.object(removal, "_write_sources", side_effect=self.set_sources).start()

    def set_sources(self, before, after):
        self.assertEqual(self.sources, before)
        self.sources = after.copy()

    def test_active_publication_switches_detaches_and_unpublishes(self):
        removal.prepare_delete(self.profile)
        self.activate.assert_called_once_with(*self.native)
        self.assertEqual(self.sources, [self.native])
        self.unpublish.assert_called_once_with(self.profile, [self.native])

    def test_inactive_publication_does_not_change_active_source(self):
        self.current.return_value = self.native
        removal.unpublish_owned(self.profile)
        self.activate.assert_not_called()
        self.assertEqual(self.sources, [self.native])

    def test_last_source_is_preserved(self):
        self.sources = [self.sid]
        with self.assertRaises(user_xkb.PublicationError):
            removal.unpublish_owned(self.profile)
        self.write.assert_not_called()
        self.unpublish.assert_not_called()

    def test_failed_unpublish_restores_configured_sources(self):
        self.unpublish.side_effect = user_xkb.PublicationError("failure")
        with self.assertRaises(user_xkb.PublicationError):
            removal.unpublish_owned(self.profile)
        self.assertEqual(self.sources, [self.sid, self.native])

    def test_unverified_publication_is_not_detached(self):
        self.pub.return_value = None
        with self.assertRaises(user_xkb.PublicationError):
            removal.prepare_delete(self.profile)
        self.write.assert_not_called()
        self.unpublish.assert_not_called()

    def test_failed_activation_preserves_everything(self):
        self.activate.return_value = ActivationResult.fail("failure")
        with self.assertRaises(user_xkb.PublicationError):
            removal.unpublish_owned(self.profile)
        self.write.assert_not_called()
        self.unpublish.assert_not_called()
