import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from uok_backends.panel_menu import MenuSnapshot, MenuService


class Menu:
    def __init__(self, *items):
        self.items = items

    def get_children(self):
        return self.items


class Item:
    def __init__(self, label, enabled=True, submenu=None):
        self.label = label
        self.enabled = enabled
        self.submenu = submenu
        self.visible = True
        self.activate = Mock()

    def get_label(self):
        return self.label

    def get_visible(self):
        return self.visible

    def get_sensitive(self):
        return self.enabled

    def get_submenu(self):
        return self.submenu


class Separator(Item):
    pass


class Check(Item):
    def get_active(self):
        return True


GTK = SimpleNamespace(MenuItem=Item, SeparatorMenuItem=Separator)


class PanelMenuTests(unittest.TestCase):
    def setUp(self):
        self.manager = Item("Métodos de entrada")
        self.manager._uok_ime_manager = True
        self.toggle = Check("IME · anthy")
        self.toggle._uok_ime_toggle = True
        self.snapshot = MenuSnapshot(Menu(Item("Español"), Separator(""),
                                          self.manager, self.toggle,
                                          Item("Nueva configuración", submenu=Menu(Item("Editor")))), GTK)

    def test_native_row_merges_two_existing_actions(self):
        rows = json.loads(self.snapshot.payload)["rows"]
        self.assertEqual(len(rows), 4)
        ime = rows[2]
        self.assertEqual((ime["kind"], ime["label"], ime["checked"]), ("ime", "Métodos de entrada", True))
        self.assertIs(self.snapshot.resolve(self.snapshot.generation, ime["action"]), self.manager)
        self.assertIs(self.snapshot.resolve(self.snapshot.generation, ime["toggle"]), self.toggle)
        self.assertEqual(rows[3]["rows"][0]["label"], "Editor")
        self.manager.activate.assert_not_called()
        self.toggle.activate.assert_not_called()

    def test_ime_row_shows_assigned_shortcut_instead_of_engine(self):
        self.toggle._uok_ime_shortcut = "Ctrl+Alt+J"
        snapshot = MenuSnapshot(Menu(self.manager, self.toggle), GTK)
        row = snapshot.rows[0]
        self.assertEqual(row["label"], "Métodos de entrada · Ctrl+Alt+J")
        self.assertNotIn("anthy", row["label"])
        self.assertIs(snapshot.resolve(snapshot.generation, row["toggle"]), self.toggle)

    def test_stale_or_disabled_actions_rejected(self):
        row = self.snapshot.rows[2]
        self.assertIsNone(self.snapshot.resolve("stale", row["toggle"]))
        self.assertIsNone(self.snapshot.resolve(self.snapshot.generation, "unknown"))
        self.toggle.enabled = False
        self.assertIsNone(self.snapshot.resolve(self.snapshot.generation, row["toggle"]))

    def test_unauthorized_bus_sender_cannot_invoke_menu(self):
        service = MenuService.__new__(MenuService)
        service._shell_sender = Mock(return_value=False)
        invocation = Mock()
        service._call(None, ":1.42", "", "", "Invoke", Mock(), invocation)
        invocation.return_dbus_error.assert_called_once()
        invocation.return_value.assert_not_called()

    def test_toggle_dispatch_is_existing_action_not_a_command(self):
        service = MenuService.__new__(MenuService)
        service.pending = True
        self.assertFalse(service._invoke(self.toggle))
        self.toggle.activate.assert_called_once()
        self.assertFalse(service.pending)
