"""One physical arrangement for the distribution editor, preview and shortcuts."""
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, Pango
from . import physical_keys


def new_frame():
    frame = Gtk.Frame()
    frame.get_style_context().add_class("uok-keyboard-frame")
    frame.set_shadow_type(Gtk.ShadowType.NONE)
    frame.set_halign(Gtk.Align.CENTER)
    frame.set_valign(Gtk.Align.CENTER)
    provider = Gtk.CssProvider()
    provider.load_from_data(b"frame {background-color: @theme_base_color; border: 1px solid @borders; border-radius: 12px;}")
    frame.get_style_context().add_provider(provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    canvas = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin=14)
    frame.add(canvas)
    return frame, canvas


def make_key(factory, code, fallback, width, height, zoom):
    btn = factory(code, fallback)
    btn.uok_position = code  # Stable physical identity independent of the label.
    btn.get_style_context().add_class("uok-keycap")
    # Multi-column keypad keys occupy exactly the same track units.
    pixels = physical_keys.key_width(1) * width + 6 * (width - 1) if code in physical_keys.KEYPAD_CODES else physical_keys.key_width(width)
    zoom.style(btn, pixels, 54 * height + 6 * (height - 1))
    label = btn.get_child()
    if isinstance(label, Gtk.Label):
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.set_max_width_chars(1)
    return btn


def append_rows(parent, rows, zoom, factory):
    for row in rows:
        line = Gtk.Box()
        zoom.spacing(line, 6)
        line.set_halign(Gtk.Align.CENTER)
        parent.pack_start(line, False, False, 0)
        for code, fallback, width in row:
            line.pack_start(make_key(factory, code, fallback, width, 1, zoom), False, False, 0)


def populate(canvas, rows, functions, keypad, zoom, factory):
    zoom.begin_geometry()
    zoom.spacing(canvas, 6)
    append_rows(canvas, physical_keys.wrap_key_items(functions, rows), zoom, factory)
    body = Gtk.Box()
    zoom.spacing(body, 18)
    body.set_halign(Gtk.Align.CENTER)
    canvas.pack_start(body, False, False, 0)
    main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    zoom.spacing(main, 6)
    body.pack_start(main, False, False, 0)
    append_rows(main, rows, zoom, factory)
    if keypad:
        pad = Gtk.Grid(column_homogeneous=True, row_homogeneous=True)
        zoom.spacing(pad, 6, grid=True)
        pad.set_valign(Gtk.Align.START)
        body.pack_start(pad, False, False, 0)
        for code, fallback, col, row, width, height in physical_keys.KEYPAD:
            pad.attach(make_key(factory, code, fallback, width, height, zoom), col, row, width, height)
