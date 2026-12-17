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


def remap_collision(config, accelerator, gtk):
    """Compare GNOME's logical accelerator with explicit, effective UOK remaps.

    Physical trigger labels are not logical keysyms (e.g. Dvorak). Compare
    the emitted action instead; non-executable drafts cannot seize an event.
    """
    if not config:
        return None
    from . import shortcut_model, manual_shortcuts
    key, modifiers = gtk.accelerator_parse(accelerator)
    if not key:
        return None
    names = {"ctrl": "Control", "alt": "Alt", "super": "Super", "shift": "Shift"}
    for entry in shortcut_model.normalize(config)["bindings"]:
        action = entry["action"]
        if action["type"] != "remap" or set(action["modifiers"]) - names.keys():
            continue
        target = manual_shortcuts.target_key(action["key"])
        native = "".join("<" + names[mod] + ">" for mod in action["modifiers"]) + target
        if gtk.accelerator_parse(native) == (key, modifiers):
            trigger = entry["trigger"]
            return "+".join([mod.title() for mod in trigger["modifiers"]] + [trigger["key"]])
    return None


def assert_no_ime_collision(config, *, gio=None, gtk=None):
    """Reject a new UOK remap that emits a registered global IME shortcut."""
    if not config or not config.get("bindings"):
        return
    if gio is None or gtk is None:
        from .session import is_gnome_wayland
        if not is_gnome_wayland():
            return
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gio, Gtk
        gio, gtk = Gio, Gtk
    source = gio.SettingsSchemaSource.get_default()
    if not source or not all(source.lookup(name, True) for name in (REGISTRY, ENTRY)):
        return
    registry = gio.Settings.new(REGISTRY)
    prefix = "/" + REGISTRY.replace(".", "/") + "/custom-keybindings/uok-ime-"
    for path in registry.get_strv("custom-keybindings"):
        if not path.startswith(prefix):
            continue
        entry = gio.Settings.new_with_path(ENTRY, path)
        try:
            command = shlex.split(entry.get_string("command"))
            if len(command) != 4 or command[1:3] != ["ime", "toggle"]:
                continue
            engine = command[3]
            if path != shortcut_path(engine) or entry.get_string("command") != shortcut_command(engine):
                continue
        except ValueError:
            continue
        raw = entry.get_string("binding")
        collision = remap_collision(config, raw, gtk)
        if collision:
            raise ValueError("El atajo " + collision + " coincide con el atajo de alternancia del IME "
                             + engine + " (" + gtk.accelerator_get_label(*gtk.accelerator_parse(raw)) + ").")
