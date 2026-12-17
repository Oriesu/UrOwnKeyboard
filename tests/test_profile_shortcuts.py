import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from uok_backends import profile_shortcuts as service, user_xkb, manual_shortcuts as manual
from uok_backends import system_xkb_install as system, gnome_wayland as bridge
from uok_backends.result import ActivationResult

ORIGINAL = 'default partial alphanumeric_keys xkb_symbols "basic" { include "us(dvorak)" include "level3(ralt_switch)" };'
REFERENCE = {"version": 1, "reference": "qwerty", "bindings": []}
CONFIG = service.bind(REFERENCE, "Ctrl+H", "Ctrl+Z", True)


class ProfileShortcutTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.profiles = self.root / "profiles"
        self.profiles.mkdir()
        self.file = self.profiles / "dvorak.json"
        self.symbols = self.root / "original"
        self.symbols.write_text(ORIGINAL)
        self.profile = {"id": "dvorak", "name": "Dvorak", "type": "imported-profile",
                        "xkb_file": str(self.symbols), "keyd_conf": "legacy.conf"}
        self.file.write_text(json.dumps(self.profile))
        self.profile["_profile_file"] = str(self.file)
        self.original_json = self.file.read_bytes()
        self.addCleanup(patch.stopall)
        self.root_xkb = self.root / "xkb"
        patch.object(user_xkb, "user_root", return_value=self.root_xkb).start()
        patch.object(user_xkb, "validate").start()
        patch.object(user_xkb, "validate_live").start()
        patch.object(user_xkb, "_check_collisions").start()
        patch.object(manual, "verify_map").start()

    def test_physical_label_and_shift_pair(self):
        self.assertEqual(len(CONFIG["bindings"]), 2)
        self.assertEqual(CONFIG["bindings"][0]["trigger"], {"key": "AC06", "modifiers": ["ctrl"]})
        self.assertEqual(CONFIG["bindings"][1]["action"]["modifiers"], ["ctrl", "shift"])
        self.assertEqual(service.remove(CONFIG, "ctrl+h", True)["bindings"], [])

    def test_local_save_uses_original_profile_and_no_publication(self):
        self.assertFalse(service.save(self.profile, CONFIG, self.profiles))
        self.assertEqual(json.loads(self.file.read_text())["shortcuts"], CONFIG)
        self.assertEqual(json.loads(self.file.read_text())["keyd_conf"], "legacy.conf")
        self.assertEqual(self.symbols.read_text(), ORIGINAL)
        self.assertEqual(list(self.profiles.iterdir()), [self.file])
        self.assertFalse(self.root_xkb.exists())

    def test_edit_symbols_and_shortcuts_keeps_same_id(self):
        from uok_backends import layout_preview
        # The local source is owned by its profile, not an arbitrary import path.
        dest = self.root / "dvorak"
        self.symbols.rename(dest)
        self.profile["xkb_file"] = str(dest)
        self.file.write_text(json.dumps({k:v for k,v in self.profile.items() if k != "_profile_file"}))
        replacement = layout_preview.edit_symbols_source(ORIGINAL,
            ['override key <AC06> { [ b, B ] };']).encode()
        sid = user_xkb.publish(self.profile)
        with patch.object(system, "strict_gnome_sources", return_value=[]):
            service.save(self.profile, CONFIG, self.profiles, name="Dvorak edited",
                         symbols=replacement, expected_symbols=ORIGINAL.encode(), symbols_dirs=(self.root,))
        updated = json.loads(self.file.read_text())
        self.assertEqual(updated["id"], "dvorak")
        self.assertEqual(updated["name"], "Dvorak edited")
        self.assertEqual(updated["shortcuts"], CONFIG)
        self.assertEqual(dest.read_bytes(), replacement)
        self.assertEqual(user_xkb.published_source_id(updated), sid)
        self.assertEqual(len(list(self.profiles.iterdir())), 1)
        self.assertEqual(len(list((self.root_xkb / "symbols").iterdir())), 1)

    def test_edit_failure_rolls_back_both_local_files(self):
        dest = self.root / "dvorak"
        self.symbols.rename(dest)
        self.profile["xkb_file"] = str(dest)
        self.file.write_text(json.dumps({k:v for k,v in self.profile.items() if k != "_profile_file"}))
        old = self.file.read_bytes()
        sid = user_xkb.publish(self.profile)
        changed = ORIGINAL.replace("us(dvorak)", "es").encode()
        with patch.object(system, "strict_gnome_sources", return_value=[]), \
             patch.object(user_xkb, "validate_live", side_effect=user_xkb.PublicationError("fail")):
            with self.assertRaises(user_xkb.PublicationError):
                service.save(self.profile, CONFIG, self.profiles, name="Renamed", symbols=changed,
                             expected_symbols=ORIGINAL.encode(), symbols_dirs=(self.root,))
        self.assertEqual(self.file.read_bytes(), old)
        self.assertEqual(dest.read_text(), ORIGINAL)
        self.assertEqual((self.root_xkb / "symbols" / sid).read_text(), ORIGINAL)

    def test_invalid_configuration_leaves_profile_unchanged(self):
        invalid = service.bind(CONFIG, "Alt+H", "Ctrl+X")
        with self.assertRaises(user_xkb.PublicationError):
            service.save(self.profile, invalid, self.profiles)
        self.assertEqual(self.file.read_bytes(), self.original_json)

    def test_shared_types_lifecycle(self):
        shared = dict(self.profile, shortcuts=service.bind(CONFIG, "Alt+V", "Alt+B"))
        sid = user_xkb.publish(shared)
        other = dict(shared, id="second")
        second = user_xkb.publish(other)
        rules = self.root_xkb / "rules/evdev.post"
        types = self.root_xkb / "types" / sid
        self.assertIn(sid, rules.read_text())
        self.assertIn(second, rules.read_text())
        self.assertEqual(user_xkb.published_source_id(shared), sid)
        user_xkb.publish(dict(shared, shortcuts=CONFIG))
        self.assertFalse(types.exists())
        self.assertNotIn(sid, rules.read_text())
        self.assertIn(second, rules.read_text())
        user_xkb.unpublish(other, [])
        self.assertFalse(rules.exists())
        self.assertFalse((types.parent / second).exists())
        self.assertEqual(user_xkb.published_source_id(shared), sid)

    def test_shared_failure_restores_previous_publication(self):
        shared = dict(self.profile, shortcuts=service.bind(CONFIG, "Alt+V", "Alt+B"))
        sid = user_xkb.publish(self.profile)
        rules = self.root_xkb / "rules/evdev.post"
        with patch.object(manual, "verify_map", side_effect=[None, ValueError("live")]):
            with self.assertRaises(user_xkb.PublicationError):
                user_xkb.publish(shared)
        self.assertEqual(user_xkb.published_source_id(self.profile), sid)
        self.assertEqual((self.root_xkb / "symbols" / sid).read_text(), ORIGINAL)
        self.assertFalse((self.root_xkb / "types" / sid).exists())
        self.assertFalse(rules.exists())
        rules.write_text("foreign")
        with self.assertRaises(user_xkb.PublicationError):
            user_xkb.publish(shared)
        self.assertEqual(rules.read_text(), "foreign")

    def test_keypad_live_failure_restores_previous_publication(self):
        keypad = dict(self.profile, shortcuts=service.bind(REFERENCE, "Ctrl+KP7", "Ctrl+Z", True))
        sid = user_xkb.publish(self.profile)
        with patch.object(manual, "verify_map", side_effect=[None, ValueError("live")]):
            with self.assertRaisesRegex(user_xkb.PublicationError, "teclado numérico publicado"):
                user_xkb.publish(keypad)
        self.assertEqual(user_xkb.published_source_id(self.profile), sid)
        self.assertEqual((self.root_xkb / "symbols" / sid).read_text(), ORIGINAL)

    def test_shared_tampering_blocks_removal(self):
        shared = dict(self.profile, shortcuts=service.bind(CONFIG, "Alt+V", "Alt+B"))
        sid = user_xkb.publish(shared)
        types = self.root_xkb / "types" / sid
        types.write_text("modified")
        with self.assertRaises(user_xkb.PublicationError):
            user_xkb.unpublish(shared, [])
        self.assertEqual(types.read_text(), "modified")

    def test_published_update_keeps_same_id_and_original(self):
        sid = user_xkb.publish(self.profile)
        with patch.object(system, "strict_gnome_sources", return_value=[]):
            service.save(self.profile, CONFIG, self.profiles)
        updated = json.loads(self.file.read_text())
        self.assertEqual(user_xkb.published_source_id(updated), sid)
        data = (self.root_xkb / "symbols" / sid).read_text()
        plan = manual.read_publication_plan(data)
        self.assertEqual(plan["source"], sid)
        self.assertEqual(user_xkb.shortcut_token(updated), plan["token"])
        self.assertNotIn("uok_state_probe", data)
        self.assertEqual(self.symbols.read_text(), ORIGINAL)
        self.assertEqual(len(list((self.root_xkb / "symbols").iterdir())), 1)
        updated["_profile_file"] = str(self.file)
        with patch.object(system, "strict_gnome_sources", return_value=[]):
            service.save(updated, None, self.profiles)
        self.assertEqual((self.root_xkb / "symbols" / sid).read_text(), ORIGINAL)
        self.assertNotIn("shortcuts", json.loads(self.file.read_text()))

    def test_republish_failure_restores_old_profile_and_publication(self):
        sid = user_xkb.publish(self.profile)
        with patch.object(system, "strict_gnome_sources", return_value=[]), \
             patch.object(user_xkb, "validate_live", side_effect=user_xkb.PublicationError("fail")):
            with self.assertRaises(user_xkb.PublicationError):
                service.save(self.profile, CONFIG, self.profiles)
        self.assertEqual(self.file.read_bytes(), self.original_json)
        self.assertEqual((self.root_xkb / "symbols" / sid).read_text(), ORIGINAL)

    def test_active_update_selects_native_fallback_and_refreshes(self):
        sid = user_xkb.publish(self.profile)
        sources = [("xkb", "es"), ("xkb", sid)]
        with patch.object(system, "strict_gnome_sources", return_value=sources), \
             patch.object(service, "is_gnome_wayland", return_value=True), \
             patch.object(bridge, "shortcuts_available", return_value=True), \
             patch.object(bridge, "current_source", side_effect=[sources[1], sources[0]]), \
             patch.object(bridge, "activate_source", return_value=ActivationResult.ok_result()) as activate, \
             patch.object(bridge, "confirm_shortcut_plan", return_value=ActivationResult.ok_result()) as confirm, \
             patch.object(system, "run") as run:
            self.assertTrue(service.save(self.profile, CONFIG, self.profiles))
        activate.assert_called_once_with("xkb", "es")
        confirm.assert_called_once()
        run.assert_not_called()

    def test_unavailable_runtime_does_not_change_configured_publication(self):
        sid = user_xkb.publish(self.profile)
        with patch.object(system, "strict_gnome_sources", return_value=[("xkb", sid)]), \
             patch.object(service, "is_gnome_wayland", return_value=True), \
             patch.object(bridge, "shortcuts_available", return_value=False):
            with self.assertRaises(user_xkb.PublicationError):
                service.save(self.profile, CONFIG, self.profiles)
        self.assertEqual(self.file.read_bytes(), self.original_json)

    def test_no_fallback_refuses_active_change(self):
        sid = user_xkb.publish(self.profile)
        with patch.object(system, "strict_gnome_sources", return_value=[("xkb", sid)]), \
             patch.object(service, "is_gnome_wayland", return_value=True), \
             patch.object(bridge, "shortcuts_available", return_value=True), \
             patch.object(bridge, "current_source", return_value=("xkb", sid)):
            with self.assertRaises(user_xkb.PublicationError):
                service.save(self.profile, CONFIG, self.profiles)
        self.assertEqual(self.file.read_bytes(), self.original_json)

    def test_unknown_active_state_after_fallback_refused(self):
        sid = user_xkb.publish(self.profile)
        sources = [("xkb", "es"), ("xkb", sid)]
        with patch.object(system, "strict_gnome_sources", return_value=sources), \
             patch.object(service, "is_gnome_wayland", return_value=True), \
             patch.object(bridge, "shortcuts_available", return_value=True), \
             patch.object(bridge, "current_source", side_effect=[sources[1], None]), \
             patch.object(bridge, "activate_source", return_value=ActivationResult.ok_result()):
            with self.assertRaises(user_xkb.PublicationError):
                service.save(self.profile, CONFIG, self.profiles)
        self.assertEqual(self.file.read_bytes(), self.original_json)

    def test_probe_and_redirected_profile_rejected(self):
        with self.assertRaises(ValueError):
            service.config(dict(self.profile, id="state_probe"))
        self.file.unlink()
        self.file.symlink_to(self.symbols)
        with self.assertRaises(ValueError):
            service.save(self.profile, CONFIG, self.profiles)

    def test_activation_fails_when_plan_not_loaded(self):
        service.save(self.profile, CONFIG, self.profiles)
        updated = json.loads(self.file.read_text())
        sid = user_xkb.publish(updated)
        with patch.object(system, "strict_gnome_sources", return_value=[("xkb", sid)]), \
             patch.object(bridge, "shortcuts_available", return_value=True), \
             patch.object(bridge, "current_source", return_value=("xkb", sid)), \
             patch.object(bridge, "source_available", return_value=True), \
             patch.object(bridge, "confirm_source", return_value=True), \
             patch.object(bridge, "confirm_shortcut_plan", return_value=ActivationResult.fail("not loaded")), \
             patch.object(bridge, "activate_source") as activate:
            self.assertFalse(system.activate_profile_gnome_wayland(updated).ok)
        activate.assert_not_called()

    def test_activation_can_publish_and_register_a_single_source(self):
        service.save(self.profile, CONFIG, self.profiles)
        updated = json.loads(self.file.read_text())
        before = [("xkb", "es")]
        after = before + [("xkb", "uok_dvorak")]
        with patch.object(system, "strict_gnome_sources", side_effect=[before, after]), \
             patch.object(service.profile_removal, "_write_sources") as write, \
             patch.object(bridge, "current_source", return_value=before[0]), \
             patch.object(bridge, "source_available", return_value=False), \
             patch.object(bridge, "refresh_source", return_value=True), \
             patch.object(bridge, "confirm_source", return_value=True), \
             patch.object(bridge, "shortcuts_available", return_value=True), \
             patch.object(bridge, "confirm_shortcut_plan", return_value=ActivationResult.ok_result()), \
             patch.object(bridge, "activate_source", return_value=ActivationResult.ok_result()) as activate:
            self.assertTrue(system.activate_profile_gnome_wayland(updated).ok)
        write.assert_called_once_with(before, after)
        activate.assert_called_once_with("xkb", "uok_dvorak")

    def test_generated_variants_change_with_config_and_are_per_profile(self):
        maps = [manual.build_publication(ORIGINAL, CONFIG, sid, verify=False)
                for sid in ("uok_dvorak", "uok_other")]
        plans = [manual.read_publication_plan(data) for data in maps]
        self.assertNotEqual(plans[0]["token"], plans[1]["token"])
        self.assertNotEqual(plans[0]["groups"], plans[1]["groups"])
        other = manual.build_publication(ORIGINAL, CONFIG, "uok_dvorak", verify=False)
        self.assertEqual(other, maps[0])

    @unittest.skipUnless(shutil.which("xkbcli"), "xkbcli not installed")
    def test_compile_real_profile(self):
        with patch.object(manual, "verify_map", wraps=ORIGINAL_VERIFY):
            manual.build_publication(ORIGINAL, CONFIG, "uok_dvorak")


ORIGINAL_VERIFY = manual.verify_map
