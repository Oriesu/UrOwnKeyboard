"""Read UOK's native GNOME IME accelerators without changing settings."""
import hashlib
from pathlib import Path
import shlex

REGISTRY = "org.gnome.settings-daemon.plugins.media-keys"
ENTRY = REGISTRY + ".custom-keybinding"


def shortcut_path(engine):
    from .ime import valid_engine, IMEError
    if not valid_engine(engine):
        raise IMEError("Motor no válido.")
    return "/" + REGISTRY.replace(".", "/") + "/custom-keybindings/uok-ime-" + hashlib.sha256(engine.encode()).hexdigest()[:24] + "/"


def shortcut_command(engine):
    return shlex.join([str(Path(__file__).resolve().parent.parent / "uok"), "ime", "toggle", engine])


def assigned_shortcuts(engines, gio=None, gtk=None):
    """Return labels only for registered bindings owned by this UOK installation."""
    if gio is None or gtk is None:
        from gi.repository import Gio, Gtk
        gio, gtk = Gio, Gtk
    source = gio.SettingsSchemaSource.get_default()
    if not source or not all(source.lookup(name, True) for name in (REGISTRY, ENTRY)):
        return {}
    registry = gio.Settings.new(REGISTRY)
    paths = set(registry.get_strv("custom-keybindings"))
    result = {}
    from .ime import valid_engine
    for engine in set(engines):
        if not valid_engine(engine):
            continue
        path = shortcut_path(engine)
        if path not in paths:
            continue
        settings = gio.Settings.new_with_path(ENTRY, path)
        if settings.get_string("command") != shortcut_command(engine):
            continue
        raw = settings.get_string("binding")
        if not raw:
            continue
        key, mods = gtk.accelerator_parse(raw)
        if key and gtk.accelerator_valid(key, mods):
            result[engine] = gtk.accelerator_get_label(key, mods)
    return result


def shortcut_label(engine):
    return assigned_shortcuts([engine]).get(engine, "") if engine else ""
