"""Stable GTK input contexts for the IME test field.

GTK3's Wayland input module can crash if GtkEntry:im-module changes while
the widget is realized or focused. Create a separate entry for each mode
before either can be realized, and switch only the visible page.
"""


class TypingProbe:
    def __init__(self, gtk, direct_available):
        self.buffer = gtk.EntryBuffer()
        self.widget = gtk.Stack()
        self.normal = gtk.Entry(
            buffer=self.buffer, placeholder_text="Escribe aquí para probar el método activo…")
        self.normal.show()
        self.widget.add_named(self.normal, "normal")
        self.direct = None
        if direct_available:
            self.direct = gtk.Entry(
                buffer=self.buffer, im_module="ibus",
                placeholder_text="Escribe aquí para probar el método activo…")
            self.direct.show()
            self.widget.add_named(self.direct, "ibus")
        self.widget.set_visible_child(self.normal)
        self.entry = self.normal

    def select(self, direct):
        target = self.direct if direct and self.direct is not None else self.normal
        if target is self.entry:
            return
        previous = self.entry
        focused = previous.has_focus()
        position = previous.get_position()
        self.entry = target
        self.widget.set_visible_child(target)
        target.set_position(position)
        if focused:
            target.grab_focus()

    def grab_focus(self):
        self.entry.grab_focus()
