"""Publish only UOK's existing indicator menu to the optional Shell bridge."""
import json
import secrets

NAME = "org.urownkeyboard.Indicator"
PATH = "/org/urownkeyboard/Indicator"
XML = f"""<node><interface name="{NAME}">
<method name="GetMenu"><arg type="s" direction="out"/></method>
<method name="Invoke"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="b" direction="out"/></method>
<method name="SetPresented"><arg type="b" direction="in"/><arg type="b" direction="out"/></method>
<signal name="MenuChanged"/>
</interface></node>"""


class MenuSnapshot:
    def __init__(self, menu, gtk=None):
        if gtk is None:
            from gi.repository import Gtk
            gtk = Gtk
        self.gtk = gtk
        self.generation = secrets.token_hex(12)
        self.actions = {}
        self.rows = self._rows(menu)
        self.payload = json.dumps({"generation": self.generation, "rows": self.rows},
                                  ensure_ascii=False)

    def _action(self, item):
        key = str(len(self.actions))
        self.actions[key] = item
        return key

    def _rows(self, menu):
        Gtk = self.gtk
        rows = []
        for item in menu.get_children():
            if not item.get_visible():
                continue
            if isinstance(item, Gtk.SeparatorMenuItem):
                rows.append({"kind": "separator"})
                continue
            if not isinstance(item, Gtk.MenuItem):
                continue
            if getattr(item, "_uok_ime_toggle", False):
                # Merge the two fallback rows into one native row.
                if rows and rows[-1]["kind"] == "ime":
                    rows[-1].update(toggle=self._action(item), checked=item.get_active(),
                                    toggleEnabled=item.get_sensitive())
                    shortcut = getattr(item, "_uok_ime_shortcut", "")
                    if shortcut:
                        rows[-1]["label"] += " · " + shortcut
                continue
            row = {"kind": "ime" if getattr(item, "_uok_ime_manager", False) else "action",
                   "label": item.get_label() or "", "enabled": item.get_sensitive()}
            if item.get_submenu():
                row.update(kind="submenu", rows=self._rows(item.get_submenu()))
            else:
                row["action"] = self._action(item)
            rows.append(row)
        return rows

    def resolve(self, generation, key):
        item = self.actions.get(key) if generation == self.generation else None
        return item if item is not None and item.get_sensitive() and item.get_visible() else None


class MenuService:
    def __init__(self, presented):
        from gi.repository import Gio, GLib
        self.Gio, self.GLib = Gio, GLib
        self.presented = presented
        self.snapshot = None
        self.pending = False
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.node = Gio.DBusNodeInfo.new_for_xml(XML)
        self.registration = self.bus.register_object(PATH, self.node.interfaces[0],
                                                     self._call, None, None)
        self.owner = Gio.bus_own_name_on_connection(self.bus, NAME, Gio.BusNameOwnerFlags.DO_NOT_QUEUE,
                                                     None, self._lost)
        self.watch = Gio.bus_watch_name_on_connection(self.bus, "org.gnome.Shell",
                                                      Gio.BusNameWatcherFlags.NONE, None, self._lost)

    def _lost(self, *_):
        self.presented(False)

    def update(self, menu):
        self.snapshot = MenuSnapshot(menu)
        self.bus.emit_signal(None, PATH, NAME, "MenuChanged", None)

    def _shell_sender(self, sender):
        try:
            result = self.bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                                        "org.freedesktop.DBus", "GetNameOwner",
                                        self.GLib.Variant("(s)", ("org.gnome.Shell",)),
                                        self.GLib.VariantType.new("(s)"),
                                        self.Gio.DBusCallFlags.NONE, 500, None)
            return result.unpack()[0] == sender
        except self.GLib.Error:
            return False

    def _call(self, _bus, sender, _path, _iface, method, parameters, invocation):
        if not self._shell_sender(sender):
            invocation.return_dbus_error(NAME + ".Denied", "Only the running GNOME Shell may use this menu")
            return
        if method == "GetMenu":
            invocation.return_value(self.GLib.Variant("(s)", (self.snapshot.payload if self.snapshot else "",)))
        elif method == "SetPresented":
            visible, = parameters.unpack()
            self.presented(bool(visible and self.snapshot))
            invocation.return_value(self.GLib.Variant("(b)", (True,)))
        elif method == "Invoke":
            generation, key = parameters.unpack()
            item = self.snapshot.resolve(generation, key) if self.snapshot and not self.pending else None
            if item is not None:
                self.pending = True
                self.GLib.idle_add(self._invoke, item)
            invocation.return_value(self.GLib.Variant("(b)", (item is not None,)))

    def _invoke(self, item):
        try:
            item.activate()
        finally:
            self.pending = False
        return False

    def close(self):
        self.presented(False)
        self.Gio.bus_unwatch_name(self.watch)
        self.Gio.bus_unown_name(self.owner)
        self.bus.unregister_object(self.registration)
