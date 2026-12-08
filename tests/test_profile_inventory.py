import unittest
from unittest.mock import patch

from uok_backends import profile_inventory, user_xkb


class ProfileInventoryTests(unittest.TestCase):
    def setUp(self):
        self.profile = {"id": "dvorak_esprog", "name": "Dvorak esprog",
                        "system_xkb_id": "dvorak_esprog", "keyd_conf": "keyd.conf"}
        self.other = {"id": "hindi", "name": "Hindi"}
        self.sources = [("xkb", "es"), ("xkb", "uok_dvorak_esprog"), ("xkb", "de")]

    def test_verified_publication_merges_without_changing_indices(self):
        with patch.object(user_xkb, "published_source_id", side_effect=["uok_dvorak_esprog", None]):
            rows, local = profile_inventory.split_sources(self.sources, [self.profile, self.other])
        self.assertEqual(rows, [(0, "xkb", "es", None),
                                (1, "xkb", "uok_dvorak_esprog", self.profile),
                                (2, "xkb", "de", None)])
        self.assertEqual(local, [self.other])

    def test_unconfigured_publication_remains_local(self):
        with patch.object(user_xkb, "published_source_id", return_value="uok_dvorak_esprog"):
            rows, local = profile_inventory.split_sources([("xkb", "es")], [self.profile])
        self.assertEqual(local, [self.profile])
        self.assertEqual(rows, [(0, "xkb", "es", None)])

    def test_unknown_ownership_preserves_both(self):
        with patch.object(user_xkb, "published_source_id", side_effect=user_xkb.PublicationError("unknown")):
            rows, local = profile_inventory.split_sources(self.sources, [self.profile])
        self.assertEqual(len(rows), 3)
        self.assertEqual(local, [self.profile])

    def test_ambiguous_ownership_is_not_merged(self):
        with patch.object(user_xkb, "published_source_id", return_value="uok_dvorak_esprog"):
            rows, local = profile_inventory.split_sources(self.sources, [self.profile, dict(self.profile)])
        self.assertIsNone(rows[1][3])
        self.assertEqual(len(local), 2)

    def test_only_exact_xkb_source_matches(self):
        sources = [("ibus", "uok_dvorak_esprog"), ("xkb", "uok_dvorak_esprog+basic")]
        with patch.object(user_xkb, "published_source_id", return_value="uok_dvorak_esprog"):
            rows, local = profile_inventory.split_sources(sources, [self.profile])
        self.assertEqual(len(rows), 2)
        self.assertEqual(local, [self.profile])

    def test_grouped_sources_keep_owned_profiles_in_uok_section(self):
        with patch.object(user_xkb, "published_source_id", side_effect=["uok_dvorak_esprog", None]):
            sources, profiles = profile_inventory.grouped_sources(self.sources, [self.profile, self.other])
        self.assertEqual(sources, [(0, "xkb", "es"), (2, "xkb", "de")])
        self.assertEqual(profiles, [(self.profile, (1, "xkb", "uok_dvorak_esprog")), (self.other, None)])

    def test_grouped_sources_do_not_hide_unverified_publications(self):
        with patch.object(user_xkb, "published_source_id", side_effect=user_xkb.PublicationError("unknown")):
            sources, profiles = profile_inventory.grouped_sources(self.sources, [self.profile])
        self.assertEqual(sources, [(0, "xkb", "es"), (1, "xkb", "uok_dvorak_esprog"), (2, "xkb", "de")])
        self.assertEqual(profiles, [(self.profile, None)])
