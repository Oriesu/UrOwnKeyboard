import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from uok_backends.ime_probe import TypingProbe


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.buffer = object()
        self.normal = Mock()
        self.normal.has_focus.return_value = True
        self.normal.get_position.return_value = 4
        self.direct = Mock()
        self.direct.has_focus.return_value = True
        self.direct.get_position.return_value = 7
        self.stack = Mock()
        self.gtk = SimpleNamespace(EntryBuffer=Mock(return_value=self.buffer),
                                   Entry=Mock(side_effect=[self.normal, self.direct]),
                                   Stack=Mock(return_value=self.stack))

    def test_static_contexts_share_buffer_and_preserve_focus(self):
        probe = TypingProbe(self.gtk, True)
        normal, direct = self.gtk.Entry.call_args_list
        self.assertIs(normal.kwargs["buffer"], self.buffer)
        self.assertNotIn("im_module", normal.kwargs)
        self.assertIs(direct.kwargs["buffer"], self.buffer)
        self.assertEqual(direct.kwargs["im_module"], "ibus")
        probe.select(True)
        self.stack.set_visible_child.assert_called_with(self.direct)
        self.direct.set_position.assert_called_once_with(4)
        self.direct.grab_focus.assert_called_once()
        count = self.stack.set_visible_child.call_count
        probe.select(True)
        self.assertEqual(self.stack.set_visible_child.call_count, count)
        probe.select(False)
        self.stack.set_visible_child.assert_called_with(self.normal)
        self.normal.set_position.assert_called_once_with(7)
        self.normal.grab_focus.assert_called_once()
        self.assertEqual(self.gtk.Entry.call_count, 2)
        self.normal.set_property.assert_not_called()
        self.direct.set_property.assert_not_called()

    def test_missing_direct_module_keeps_normal_entry(self):
        probe = TypingProbe(self.gtk, False)
        probe.select(True)
        self.assertIs(probe.entry, self.normal)
        self.gtk.Entry.assert_called_once()
        self.stack.set_visible_child.assert_called_once_with(self.normal)
        self.normal.set_property.assert_not_called()

    def test_switch_does_not_steal_focus(self):
        probe = TypingProbe(self.gtk, True)
        self.normal.has_focus.return_value = False
        probe.select(True)
        self.direct.grab_focus.assert_not_called()
        probe.grab_focus()
        self.direct.grab_focus.assert_called_once()


try:
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk
    GTK_READY = Gtk.init_check()[0]
except (ImportError, ValueError):
    GTK_READY = False


@unittest.skipUnless(GTK_READY, "GTK display unavailable")
class GtkProbeTests(unittest.TestCase):
    def test_real_entries_keep_text_and_module_across_switches(self):
        window = Gtk.Window()
        probe = TypingProbe(Gtk, True)
        window.add(probe.widget)
        window.show_all()
        try:
            normal_module = probe.normal.get_property("im-module")
            self.assertEqual(probe.direct.get_property("im-module"), "ibus")
            probe.normal.set_text("hola")
            probe.normal.set_position(2)
            for _ in range(5):
                probe.select(True)
                self.assertIs(probe.widget.get_visible_child(), probe.direct)
                self.assertEqual(probe.direct.get_text(), "hola")
                self.assertEqual(probe.direct.get_property("im-module"), "ibus")
                probe.select(False)
                self.assertIs(probe.widget.get_visible_child(), probe.normal)
                self.assertEqual(probe.normal.get_text(), "hola")
                self.assertEqual(probe.normal.get_property("im-module"), normal_module)
            probe.select(True)
            probe.direct.set_text("日本語")
            probe.select(False)
            self.assertEqual(probe.normal.get_text(), "日本語")
        finally:
            window.destroy()
