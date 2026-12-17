import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from uok_backends import ime_shortcuts as shortcuts


class ShortcutDisplayTests(unittest.TestCase):
    def setUp(self):
        self.engine = "anthy"
        self.path = shortcuts.shortcut_path(self.engine)
        self.registry = Mock()
        self.registry.get_strv.return_value = [self.path]
        self.entry = Mock()
        self.values = {"command": shortcuts.shortcut_command(self.engine), "binding": "<Control><Alt>j"}
        self.entry.get_string.side_effect = self.values.get
        self.gio = SimpleNamespace(
            SettingsSchemaSource=Mock(), Settings=Mock())
        self.gio.Settings.new.return_value = self.registry
        self.gio.Settings.new_with_path.return_value = self.entry
        self.gtk = Mock()
        self.gtk.accelerator_parse.return_value = (106, 12)
        self.gtk.accelerator_valid.return_value = True
        self.gtk.accelerator_get_label.return_value = "Ctrl+Alt+J"

    def read(self, *engines):
        return shortcuts.assigned_shortcuts(engines, self.gio, self.gtk)

    def test_only_assigned_engine_shows_its_shortcut(self):
        self.assertEqual(self.read("anthy", "libpinyin"), {"anthy": "Ctrl+Alt+J"})
        self.gio.Settings.new_with_path.assert_called_once_with(shortcuts.ENTRY, self.path)

    def test_removed_binding_not_shown_even_if_values_remain(self):
        self.registry.get_strv.return_value = []
        self.assertEqual(self.read("anthy"), {})
        self.gio.Settings.new_with_path.assert_not_called()

    def test_foreign_command_and_empty_binding_not_shown(self):
        self.values["command"] = "other-program"
        self.assertEqual(self.read("anthy"), {})
        self.values["command"] = shortcuts.shortcut_command(self.engine)
        self.values["binding"] = ""
        self.assertEqual(self.read("anthy"), {})

    def test_missing_schemas_and_invalid_accelerators(self):
        self.gio.SettingsSchemaSource.get_default.return_value.lookup.return_value = None
        self.assertEqual(self.read("anthy"), {})
        self.gio.Settings.new.assert_not_called()
        self.gio.SettingsSchemaSource.get_default.return_value.lookup.return_value = True
        self.gtk.accelerator_valid.return_value = False
        self.assertEqual(self.read("anthy"), {})


class ProfileCollisionTests(unittest.TestCase):
    def setUp(self):
        self.config = {"version": 1, "reference": "original", "bindings": [
            {"trigger": {"key": "AC06", "modifiers": ["ctrl"]},
             "action": {"type": "remap", "key": "z", "modifiers": ["ctrl"]}}
        ]}
        self.gtk = Mock()
        self.gtk.accelerator_parse.side_effect = lambda value: {
            "<Control>z": (122, 4), "<Primary>z": (122, 4),
            "<Control>h": (104, 4), "<Control><Shift>z": (122, 5)
        }.get(value, (0, 0))

    def test_conflict_checks_logical_output_not_physical_qwerty_label(self):
        self.assertEqual(shortcuts.remap_collision(self.config, "<Primary>z", self.gtk), "Ctrl+AC06")
        self.assertIsNone(shortcuts.remap_collision(self.config, "<Control>h", self.gtk))
        self.assertIsNone(shortcuts.remap_collision(self.config, "<Control><Shift>z", self.gtk))

    def test_profile_save_checks_registered_ime_binding(self):
        gio = Mock()
        registry = gio.Settings.new.return_value
        registry.get_strv.return_value = [shortcuts.shortcut_path("anthy")]
        entry = gio.Settings.new_with_path.return_value
        values = {"command": shortcuts.shortcut_command("anthy"), "binding": "<Primary>z"}
        entry.get_string.side_effect = values.get
        self.gtk.accelerator_get_label.return_value = "Ctrl+Z"
        with self.assertRaisesRegex(ValueError, "IME anthy"):
            shortcuts.assert_no_ime_collision(self.config, gio=gio, gtk=self.gtk)
        values["binding"] = "<Control>h"
        shortcuts.assert_no_ime_collision(self.config, gio=gio, gtk=self.gtk)
        values["binding"] = "<Primary>z"
        values["command"] = "foreign-program"
        shortcuts.assert_no_ime_collision(self.config, gio=gio, gtk=self.gtk)
