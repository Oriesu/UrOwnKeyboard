import configparser
import re
from pathlib import Path

from . import source_utils
from .source_utils import (
    unique_sources, sources_from_layouts_variants, source_id_from_layout_variant,
    parse_gsettings_sources_literal, gsettings_get, xfconf_get, read_gsettings_array,
    split_csv_nonempty, split_csv_keep_empty,
    ibus_engine_to_source_id, desktop_layout_value_to_source_id,
)
from .session import desktop_text as current_desktop_text
from .session import session_type as current_session_type

GNOME_INPUT_SOURCES_SCHEMA = "org.gnome.desktop.input-sources"
GNOME_INPUT_SOURCES_KEY = "sources"
IBUS_GENERAL_SCHEMA = "org.freedesktop.ibus.general"
IBUS_ENGINE_KEYS = ("engines-order", "preload-engines")


def gnome_sources():
    raw = gsettings_get(GNOME_INPUT_SOURCES_SCHEMA, GNOME_INPUT_SOURCES_KEY)
    return parse_gsettings_sources_literal(raw)


def xfce_keyboard_layout_sources():
    layouts = xfconf_get("keyboard-layout", "/Default/XkbLayout")
    variants = xfconf_get("keyboard-layout", "/Default/XkbVariant")
    return sources_from_layouts_variants(layouts, variants)

def setxkbmap_sources():
    return unique_sources(("xkb", source_id_from_layout_variant(layout, variant))
                          for layout, variant in source_utils.setxkbmap_layout_variant_pairs())


def kde_kxkbrc_sources():
    paths = [Path.home() / ".config" / "kxkbrc",Path.home() / ".kde" / "share" / "config" / "kxkbrc"]
    config_path = next((p for p in paths if p.exists()), None)
    if not config_path:
        return []
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        parser.read(config_path, encoding="utf-8")
    except Exception:
        return []
    section = next((name for name in parser.sections() if name.casefold() == "layout"), None)
    if section is None:
        return []
    layouts = parser.get(section, "LayoutList", fallback=parser.get(section, "layouts", fallback=""))
    variants = parser.get(section, "VariantList", fallback=parser.get(section, "variants", fallback=""))
    return sources_from_layouts_variants(layouts, variants)


def _lxqt_clean_conf_value(value):
    value = str(value or "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        value = value[1:-1]
    return value


def lxqt_session_sources():
    path = Path.home() / ".config" / "lxqt" / "session.conf"
    if not path.exists():
        return []
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    try:
        parser.read(path, encoding="utf-8")
    except Exception:
        return []
    section = next((name for name in parser.sections() if name.casefold() == "keyboard"), None)
    if section is None:
        return []
    layouts = _lxqt_clean_conf_value(parser.get(section, "layout", fallback=""))
    variants = _lxqt_clean_conf_value(parser.get(section, "variant", fallback=""))
    return sources_from_layouts_variants(layouts, variants)


def ibus_engine_to_source(engine):
    source_id = ibus_engine_to_source_id(engine)
    return ("xkb", source_id) if source_id else None


def _desktop_keyboard_sources(schema):
    return unique_sources(("xkb", sid) for raw in read_gsettings_array(schema, "layouts")
                          if (sid := desktop_layout_value_to_source_id(raw)))


def mate_keyboard_sources():
    return _desktop_keyboard_sources("org.mate.peripherals-keyboard-xkb.kbd")


def libgnomekbd_keyboard_sources():
    return _desktop_keyboard_sources("org.gnome.libgnomekbd.keyboard")


def ibus_xkb_sources():
    # Do not use `ibus list-engine`: it returns every installed engine and
    # pollutes UOK's system-source menu with hundreds of layouts. Keep only
    # engines explicitly configured by the user.
    engines = []
    for key in IBUS_ENGINE_KEYS:
        for engine in read_gsettings_array(IBUS_GENERAL_SCHEMA, key):
            if engine not in engines:
                engines.append(engine)
    out = []
    for engine in engines:
        source = ibus_engine_to_source(engine)
        if source:
            out.append(source)
    return unique_sources(out)

def xkb_plugin_rc_files():
    panel_dir = Path.home() / ".config" / "xfce4" / "panel"
    if not panel_dir.exists():
        return []
    return sorted(panel_dir.glob("xkb-plugin-*.rc"))

def parse_xkb_plugin_rc_file(path):
    try:
        text = Path(path).read_text(encoding="utf-8", errors="ignore")
    except Exception:
        return []
    layouts = []
    variants = []
    for line in text.splitlines():
        clean = line.strip()
        if not clean or clean.startswith("#") or "=" not in clean:
            continue
        key, value = clean.split("=", 1)
        key = key.strip().lower()
        value = value.strip()
        if key in {"layout", "layouts", "kbd_layouts", "model_layouts"}:
            layouts.extend(split_csv_nonempty(value))
        elif key in {"variant", "variants", "kbd_variants", "model_variants"}:
            variants.extend(split_csv_keep_empty(value))
    if not layouts:
        for match in re.finditer(r"(?im)^\s*[^=\n]*layout[^=\n]*=\s*([^\n]+)$", text):
            layouts.extend(split_csv_nonempty(match.group(1).strip()))
    if not variants:
        for match in re.finditer(r"(?im)^\s*[^=\n]*variant[^=\n]*=\s*([^\n]+)$", text):
            variants.extend(split_csv_keep_empty(match.group(1).strip()))
    clean_layouts = []
    clean_variants = []
    for value in layouts:
        value = value.strip()
        value = value.split()[0] if value.split() else value
        if re.fullmatch(r"[a-z]{2,3}([+_][A-Za-z0-9_-]+)?", value):
            clean_layouts.append(value.replace("_", "+"))
    for value in variants:
        value = value.strip()
        value = value.split()[0] if value.split() else value
        if re.fullmatch(r"[A-Za-z0-9_-]*", value):
            clean_variants.append(value)
    while len(clean_variants) < len(clean_layouts):
        clean_variants.append("")
    out = []
    for layout, variant in zip(clean_layouts, clean_variants):
        source_id = layout if "+" in layout else source_id_from_layout_variant(layout, variant)
        if source_id:
            out.append(("xkb", source_id))
    return unique_sources(out)

def xfce_xkb_plugin_sources():
    out = []
    for path in xkb_plugin_rc_files():
        out.extend(parse_xkb_plugin_rc_file(path))
    return unique_sources(out)


def sources_for_desktop(desktop_text, session_type=""):
    text = (desktop_text or "").lower()
    session = (session_type or "").lower()
    if "kde" in text or "plasma" in text:
        return unique_sources(kde_kxkbrc_sources() + setxkbmap_sources() + ibus_xkb_sources())
    if "xfce" in text:
        return unique_sources(xfce_xkb_plugin_sources() + xfce_keyboard_layout_sources()
                              + setxkbmap_sources() + gnome_sources() + ibus_xkb_sources())
    if "mate" in text:
        return unique_sources(mate_keyboard_sources() + libgnomekbd_keyboard_sources()
                              + gnome_sources() + ibus_xkb_sources() + setxkbmap_sources())
    if "cinnamon" in text:
        return unique_sources(gnome_sources() + libgnomekbd_keyboard_sources()
                              + ibus_xkb_sources() + setxkbmap_sources())
    if "lxqt" in text:
        return unique_sources(lxqt_session_sources() + setxkbmap_sources() + ibus_xkb_sources())
    # GNOME Wayland must avoid setxkbmap as a source of truth.
    if "gnome" in text and session == "wayland":
        return unique_sources(gnome_sources())
    return unique_sources(gnome_sources() + setxkbmap_sources())


def current_sources():
    return sources_for_desktop(current_desktop_text(), current_session_type())
