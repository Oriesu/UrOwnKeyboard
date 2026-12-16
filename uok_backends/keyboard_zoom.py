"""Viewport-local keyboard zoom; never handles keys outside the widget."""
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk

MIN_ZOOM, MAX_ZOOM = 50, 150


def zoom_value(current, step):
    return min(MAX_ZOOM, max(MIN_ZOOM, current + step))


class KeyboardZoom:
    def __init__(self, redraw):
        self.percent = 100
        self.redraw = redraw
        self.controls = Gtk.Box(spacing=4)
        for label, change in (("−", -1), ("100%", None), ("+", 1)):
            button = Gtk.Button(label=label)
            button.connect("clicked", lambda _, n=change: self.change(n))
            button.set_tooltip_text("Ctrl+− / Ctrl++ · Ctrl+0 · Ctrl+rueda sobre el teclado")
            self.controls.pack_start(button, False, False, 0)
            if change is None:
                self.reset = button
        self.provider = Gtk.CssProvider()
        self.update_style()

    def px(self, value):
        return max(1, round(value * self.percent / 100))

    def update_style(self):
        self.provider.load_from_data(
            (f"button {{font-size: {13 * self.percent / 100:.2f}px; padding: {self.px(2)}px {self.px(4)}px; "
             "min-width: 0; min-height: 0;}").encode())

    def change(self, step):
        new = 100 if step is None else zoom_value(self.percent, step)
        if new != self.percent:
            self.percent = new
            self.reset.set_label(f"{new}%")
            self.update_style()
            self.redraw()
            if hasattr(self, "viewport"):
                self.viewport.grab_focus()

    def style(self, button, width, height):
        button.get_style_context().add_provider(self.provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
        button.set_size_request(self.px(width), self.px(height))
        button.connect("key-press-event", self.key_press)

    def bind(self, widget):
        self.viewport = widget
        widget.set_can_focus(True)
        widget.add_events(Gdk.EventMask.SCROLL_MASK | Gdk.EventMask.SMOOTH_SCROLL_MASK)
        widget.connect("scroll-event", self.scroll)
        widget.connect("key-press-event", self.key_press)

    def key_press(self, _, event):
        if not event.state & Gdk.ModifierType.CONTROL_MASK:
            return False
        key = Gdk.keyval_name(event.keyval)
        if key in ("plus", "equal", "KP_Add"):
            self.change(1)
        elif key in ("minus", "KP_Subtract"):
            self.change(-1)
        elif key in ("0", "KP_0"):
            self.change(None)
        else:
            return False
        return True

    def scroll(self, _, event):
        if not event.state & Gdk.ModifierType.CONTROL_MASK:
            return False
        if event.direction == Gdk.ScrollDirection.UP:
            self.change(1)
        elif event.direction == Gdk.ScrollDirection.DOWN:
            self.change(-1)
        elif event.direction == Gdk.ScrollDirection.SMOOTH:
            _, _, dy = event.get_scroll_deltas()
            if dy:
                self.change(-1 if dy > 0 else 1)
        else:
            return False
        return True
