import os
for _var in ("LD_LIBRARY_PATH","LD_PRELOAD","GTK_PATH","GIO_EXTRA_MODULES","GI_TYPELIB_PATH"):
    if "/snap/" in os.environ.get(_var, ""):
        os.environ.pop(_var, None)

def _sanitize_snap_gtk_environment():
    for name in ("LD_LIBRARY_PATH","LD_PRELOAD","GTK_PATH","GIO_EXTRA_MODULES","GI_TYPELIB_PATH"):
        value = os.environ.get(name, "")
        if "/snap/" in value:
            os.environ.pop(name, None)

_sanitize_snap_gtk_environment()
import re
import ctypes
import json
import subprocess
import tempfile
import sys
from pathlib import Path
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk
from uok_xkb_symbols import keysym_to_text, text_to_keysym, validate_keysym_text, SPECIAL_KEYSYMS
from uok_xkb_sources import load_xkb_sources, source_id_to_include, layout_label
from uok_backends.session import desktop_text, is_gnome_wayland
from uok_backends import profile_store, profile_inventory, user_xkb, shortcut_editor, physical_keys
from uok_xkb_sources import include_to_source_id
from uok_backends import layout_preview, keyboard_zoom, keyboard_view, gnome_wayland

HOME = Path.home()
CONFIG = HOME / ".config" / "teclado-indicador"
CURRENT_PROFILE = CONFIG / "current-profile.json"
USER_XKB = HOME / ".xkb" / "symbols"

def uok_editor_mate_layouts_from_gsettings():
    desktop = desktop_text()
    if "mate" not in desktop:
        return []
    try:
        result = subprocess.run(["gsettings","get","org.mate.peripherals-keyboard-xkb.kbd","layouts"],text=True,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
    except Exception:
        return []
    if result.returncode != 0:
        return []
    raw_layouts = re.findall(r"'([^']+)'", result.stdout.strip())
    rows = []

    for raw in raw_layouts:
        raw = (raw or "").strip()
        if not raw:
            continue
        if "+" in raw:
            layout, variant = raw.split("+", 1)
        elif "(" in raw and raw.endswith(")"):
            layout, variant = raw[:-1].split("(", 1)
        else:
            layout, variant = raw, ""
        layout = layout.strip()
        variant = variant.strip()
        if not layout:
            continue
        include = layout if not variant else f"{layout}({variant})"
        source_id = layout if not variant else f"{layout}+{variant}"
        label = layout_label(layout, variant)
        rows.append({"section":"Añadidas del sistema","kind":"system-other","id":f"mate-gsettings:{source_id}","source_id":source_id,"include":include,
            "label":label,"description":"Distribución añadida en los ajustes de MATE","xkb_file":""})
    return rows

def uok_editor_merge_mate_gsettings_layouts(source_items):
    rows = uok_editor_mate_layouts_from_gsettings()
    if not rows:
        return source_items
    seen = set()
    merged = []
    for row in rows:
        key = row.get("source_id") or row.get("include") or row.get("id")
        if key in seen:
            continue
        seen.add(key)
        merged.append(row)
    for item in source_items:
        key = item.get("source_id") or item.get("include") or item.get("id")
        if key in seen and item.get("section") != "UOK":
            continue
        merged.append(item)
    return merged

LEVEL_NAMES = ["Normal","Shift","AltGr","AltGr + Shift"]

def layout_rows(positions, geometry="iso"):
    return physical_keys.layout_rows(positions, geometry)


def uok_editor_is_mate_desktop():
    return "mate" in desktop_text()

def uok_editor_run_cmd(args):
    import subprocess
    return subprocess.run(args, text=True, capture_output=True)

def uok_editor_mate_system_sources():
    if not uok_editor_is_mate_desktop():
        return []
    out = []
    seen = set()
    # 1) XKB activo/configurado en la sesión.
    result = uok_editor_run_cmd(["setxkbmap", "-query"])
    if result.returncode == 0:
        layout_line = ""
        variant_line = ""
        for line in result.stdout.splitlines():
            line = line.strip()
            if line.startswith("layout:"):
                layout_line = line.split(":", 1)[1].strip()
            elif line.startswith("variant:"):
                variant_line = line.split(":", 1)[1].strip()
        layouts = [x.strip() for x in layout_line.split(",") if x.strip()]
        variants = [x.strip() for x in variant_line.split(",")] if variant_line else []
        while len(variants) < len(layouts):
            variants.append("")
        for layout, variant in zip(layouts, variants):
            sid = layout if not variant else f"{layout}+{variant}"
            if sid in seen:
                continue
            seen.add(sid)
            out.append({"kind":"system-xkb","id":sid,"label":layout_label(layout, variant),"layout":layout,"variant":variant})
    # 2) IBus configurado, no todos los motores instalados.
    result = uok_editor_run_cmd(["gsettings","get","org.freedesktop.ibus.general","preload-engines"])
    if result.returncode == 0:
        engine_ids = re.findall(r"'([^']+)'", result.stdout.strip())
        for engine_id in engine_ids:
            if not engine_id.startswith("xkb:"):
                continue
            parts = engine_id.split(":")
            layout = parts[1] if len(parts) > 1 else ""
            variant = parts[2] if len(parts) > 2 else ""
            if not layout:
                continue
            sid = layout if not variant else f"{layout}+{variant}"
            if sid in seen:
                continue
            seen.add(sid)
            out.append({"kind":"system-ibus","id":engine_id,"label":layout_label(layout,variant),"layout":layout,"variant":variant})
    return out

def uok_editor_system_source_rows():
    return [{"id": source["id"],"label":source["label"],"display":f'{source["label"]} — sistema',"kind":source["kind"]}
        for source in uok_editor_mate_system_sources()]




def run(cmd):
    try:
        return subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError as e:
        return subprocess.CompletedProcess(cmd, 127, "", str(e))

def load_current_profile():
    if is_gnome_wayland():
        source = gnome_wayland.current_source()
        if not source:
            return None
        for profile in profile_store.load_profiles(CONFIG / "profiles"):
            try:
                if source == ("xkb", user_xkb.published_source_id(profile)):
                    return dict(profile, type="imported-profile")
            except (OSError, ValueError, user_xkb.PublicationError):
                continue
        return {"type": "gnome-source", "source_type": source[0], "source_id": source[1]}
    if not CURRENT_PROFILE.exists():
        return None
    try:
        return json.loads(CURRENT_PROFILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None

def parse_include_name(include_name):
    include_name = (include_name or "").strip()
    m = re.fullmatch(r"([^()]+)\(([^()]+)\)", include_name)
    if m:
        return m.group(1), m.group(2)
    return include_name, ""

def x11_active_group_index():
    display_name = os.environ.get("DISPLAY")
    if not display_name:
        return None
    try:
        x11 = ctypes.CDLL("libX11.so.6")
    except Exception:
        return None

    class XkbStateRec(ctypes.Structure):
        _fields_ = [("group",ctypes.c_ubyte),("locked_group",ctypes.c_ubyte),("base_group",ctypes.c_ushort),("latched_group",ctypes.c_ushort),
            ("mods",ctypes.c_ubyte),("base_mods",ctypes.c_ubyte),("latched_mods",ctypes.c_ubyte),("locked_mods",ctypes.c_ubyte),("compat_state",ctypes.c_ubyte),
            ("grab_mods",ctypes.c_ubyte),("compat_grab_mods",ctypes.c_ubyte),("lookup_mods",ctypes.c_ubyte),("compat_lookup_mods",ctypes.c_ubyte),
            ("ptr_buttons",ctypes.c_ushort)]
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    x11.XkbGetState.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(XkbStateRec)]
    x11.XkbGetState.restype = ctypes.c_int
    display = x11.XOpenDisplay(display_name.encode())
    if not display:
        return None
    try:
        state = XkbStateRec()
        XkbUseCoreKbd = 0x0100
        ok = x11.XkbGetState(display, XkbUseCoreKbd, ctypes.byref(state))
        if ok == 0:
            return int(state.group)
    finally:
        x11.XCloseDisplay(display)
    return None

def setxkbmap_query_groups():
    result = run(["setxkbmap", "-query"])
    layouts = []
    variants = []
    if result.returncode == 0:
        for line in result.stdout.splitlines():
            clean = line.strip()
            if clean.startswith("layout:"):
                raw = clean.split(":", 1)[1].strip()
                layouts = [x.strip() for x in raw.split(",")]
            elif clean.startswith("variant:"):
                raw = clean.split(":", 1)[1].strip()
                variants = [x.strip() for x in raw.split(",")]
    while len(variants) < len(layouts):
        variants.append("")
    return list(zip(layouts, variants))

def active_xkb_group_include():
    # Detecta el grupo/layout activo real usando X11/XKB.
    # Esto cubre el caso donde GNOME cambia el teclado, pero
    # org.gnome.desktop.input-sources current sigue en 0.
    group = x11_active_group_index()
    groups = setxkbmap_query_groups()
    if group is not None and groups and 0 <= group < len(groups):
        layout, variant = groups[group]
        if layout:
            return f"{layout}({variant})" if variant else layout
    # Fallback opcional si el usuario tiene alguna herramienta externa.
    for cmd in (["xkb-switch"],["xkblayout-state","print","%s"]):
        result = run(cmd)
        if result.returncode == 0:
            value = result.stdout.strip()
            if value:
                return source_id_to_include(value)
    return ""

def gnome_current_include():
    result = run(["gsettings", "get", "org.gnome.desktop.input-sources", "sources"])
    if result.returncode != 0:
        return ""
    sources_text = result.stdout.strip()
    result = run(["gsettings", "get", "org.gnome.desktop.input-sources", "current"])
    current_index = 0
    if result.returncode == 0:
        try:
            current_index = int(result.stdout.strip().replace("uint32", "").strip())
        except Exception:
            current_index = 0
    sources = re.findall(r"\('xkb',\s*'([^']+)'\)", sources_text)
    if not sources:
        return ""
    if current_index < 0 or current_index >= len(sources):
        current_index = 0
    return source_id_to_include(sources[current_index])

def setxkbmap_query_include():
    groups = setxkbmap_query_groups()
    if not groups:
        return ""
    layout, variant = groups[0]
    if not layout:
        return ""
    return f"{layout}({variant})" if variant else layout

def xkb_dump_from_include(include_name):
    try:
        return layout_preview.compile_layout(include_name)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return ""

def current_display_symbols_text():
    display = os.environ.get("DISPLAY")
    if not display:
        return ""
    for cmd in (["xkbcomp", "-xkb", display, "-"], ["xkbcomp", display, "-"]):
        result = run(cmd)
        if result.returncode == 0:
            return result.stdout
    return ""

def active_base_include():
    profile = load_current_profile()
    if profile:
        profile_type = profile.get("type")
        if profile_type == "imported-profile" and profile.get("id"):
            return profile["id"]
        if profile_type == "gnome-source" and profile.get("source_type") == "xkb":
            include = source_id_to_include(profile.get("source_id", ""))
            if include:
                return include
    if is_gnome_wayland():
        return "es"  # initial editable fallback, not an assertion of the active source
    xkb_group_include = active_xkb_group_include()
    if xkb_group_include:
        return xkb_group_include
    gnome_include = gnome_current_include()
    if gnome_include:
        return gnome_include
    query_include = setxkbmap_query_include()
    if query_include:
        return query_include
    return "es"

def xkb_include_from_current():
    return active_base_include()

def current_symbols_text():
    profile = load_current_profile()
    # 1. Perfil importado UOK activo: compilar el layout completo.
    # El archivo del perfil puede ser sólo un wrapper con include "...";
    # para editar necesitamos el mapa resuelto completo.
    if profile and profile.get("type") == "imported-profile":
        try:
            return layout_preview.compile_profile(profile)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return ""
    # 2. Fuente GNOME seleccionada desde el menú de UrOwnKeyboard.
    # Esto es más fiable que XkbGetState en GNOME, porque el grupo XKB puede seguir
    # apareciendo como 0 aunque el teclado real haya cambiado.
    if profile and profile.get("type") == "gnome-source" and profile.get("source_type") == "xkb":
        include = source_id_to_include(profile.get("source_id", ""))
        text = xkb_dump_from_include(include)
        if text:
            return text
    if is_gnome_wayland():
        return xkb_dump_from_include("es")  # no XWayland query for a native source
    # 3. Grupo XKB activo real, si se puede detectar.
    xkb_group_include = active_xkb_group_include()
    text = xkb_dump_from_include(xkb_group_include)
    if text:
        return text
    # 4. Fuente GNOME activa por gsettings.
    gnome_include = gnome_current_include()
    text = xkb_dump_from_include(gnome_include)
    if text:
        return text
    # 5. Fallback setxkbmap.
    query_include = setxkbmap_query_include()
    text = xkb_dump_from_include(query_include)
    if text:
        return text
    # 6. Último recurso: mapa cargado en DISPLAY.
    return current_display_symbols_text()

def parse_key_symbols(text):
    return layout_preview.parse_symbols(text)

def parse_keycodes(text):
    return physical_keys.parse_keycodes(text)

def keycap_symbol(symbols, fallback):
    if not symbols:
        return fallback
    normal = keysym_to_text(symbols[0]) if len(symbols) > 0 else ""
    shift = keysym_to_text(symbols[1]) if len(symbols) > 1 else ""
    if normal == "space":
        return "Space"
    if normal and shift and normal != shift:
        return f"{normal}/{shift}"
    if normal:
        return normal
    if shift:
        return shift
    text = keysym_to_text(fallback)
    return text if text else fallback

def normalized_symbols_for_values(values):
    syms = []
    for index, v in enumerate(values):
        raw = v or ""
        if not raw.strip():
            syms.append("NoSymbol")
            continue
        ok, message = validate_keysym_text(raw)
        if not ok:
            raise ValueError(message or f"Valor inválido en el nivel {index + 1}: {raw}")
        syms.append(text_to_keysym(raw) or "NoSymbol")
    while len(syms) < 4:
        syms.append("NoSymbol")
    return syms[:4]

class EditKeyDialog(Gtk.Dialog):
    def __init__(self, parent, code, current_values):
        super().__init__(title=f"Editar tecla <{code}>", transient_for=parent, flags=0)
        self.set_modal(True)
        self.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        self.add_button("Guardar", Gtk.ResponseType.OK)
        self.set_default_size(560, 260)
        self.entries = []
        box = self.get_content_area()
        box.set_spacing(8)
        box.set_margin_top(12)
        box.set_margin_bottom(12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        info = Gtk.Label(label="Valores actuales de la tecla. Cambia sólo lo que quieras modificar.")
        info.set_xalign(0)
        box.pack_start(info, False, False, 0)
        grid = Gtk.Grid(column_spacing=8, row_spacing=8)
        grid.set_valign(Gtk.Align.START)
        box.pack_start(grid, False, False, 0)
        levels = (["Sin NumLock", "Con NumLock", "AltGr", "AltGr + Shift"]
                  if code in physical_keys.KEYPAD_CODES - {"NMLK"} else LEVEL_NAMES)
        for i, name in enumerate(levels):
            lab = Gtk.Label(label=name)
            lab.set_xalign(0)
            grid.attach(lab, 0, i, 1, 1)
            entry = Gtk.Entry()
            entry.set_hexpand(True)
            entry.set_text(current_values[i])
            grid.attach(entry, 1, i, 1, 1)
            self.entries.append(entry)
            combo = Gtk.ComboBoxText()
            for s in SPECIAL_KEYSYMS:
                combo.append_text(s)
            combo.set_active(0)
            combo.connect("changed", self._special_selected, entry)
            grid.attach(combo, 2, i, 1, 1)
        self.show_all()

    def _special_selected(self, combo, entry):
        val = combo.get_active_text()
        if val:
            entry.set_text(val)

    def values(self):
        return [entry.get_text() for entry in self.entries]

class CaptureKeyDialog(Gtk.Dialog):
    def __init__(self, parent, keycode_to_name):
        super().__init__(title="Añadir tecla física", transient_for=parent, flags=0)
        self.keycode_to_name = keycode_to_name
        self.detected = None
        self.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        self.set_modal(True)
        self.set_default_size(420, 140)
        label = Gtk.Label(label="Pulsa la tecla física que quieres añadir al editor.")
        label.set_margin_top(20)
        label.set_margin_bottom(20)
        label.set_margin_start(20)
        label.set_margin_end(20)
        self.get_content_area().pack_start(label, True, True, 0)
        self.connect("key-press-event", self.on_key_press)
        self.show_all()

    def on_key_press(self, _widget, event):
        code = self.keycode_to_name.get(event.hardware_keycode)
        if code:
            self.detected = code
            self.response(Gtk.ResponseType.OK)
        return True





def uok_editor_append_mate_system_sources(source_items):
    if not uok_editor_is_mate_desktop():
        return source_items
    if not isinstance(source_items, list):
        return source_items
    rows = uok_editor_system_source_rows()
    if not rows:
        return source_items
    added = []
    for row in rows:
        layout_id = row.get("id", "")
        label = row.get("label") or layout_id
        if not layout_id:
            continue
        added.append({
            "section":"Añadidas del sistema","kind":"system-other","id":f"mate-system:{layout_id}","source_id":layout_id,"include":layout_id,
            "label":label,"description":"Distribución del sistema añadida","xkb_file":""})
    # Quitar versiones anteriores de esta misma sección para no duplicar.
    cleaned = []
    for item in source_items:
        if isinstance(item, dict) and item.get("section") == "Añadidas del sistema":
            continue
        cleaned.append(item)
    return added + cleaned

class UokLayoutEditor(Gtk.Window):
    def __init__(self):
        super().__init__(title="UrOwnKeyboard - Editor visual")
        self.set_default_size(1180, 620)
        self.maximize()  # Start maximized, but keep normal window controls.
        self.connect("destroy", Gtk.main_quit)
        text = current_symbols_text()
        self.base_keymap = text
        self.base_symbols = parse_key_symbols(text)
        self.layout_keycodes = parse_keycodes(text)
        self.keycode_to_name = physical_keys.session_keycodes()
        self.captured_positions = set()
        self.hardware_inventory = physical_keys.hardware_inventory()
        self.hardware_keys = physical_keys.advertised_positions(self.hardware_inventory)
        self.geometry = "auto"
        self.positions = physical_keys.visible_positions(self.layout_keycodes, self.base_symbols,
                                                        self.hardware_keys, geometry=self.geometry)
        self.layout_rows = layout_rows(self.positions, physical_keys.row_geometry(self.geometry, self.positions))
        self.include_name = xkb_include_from_current()
        self.changes = {}
        self.saved_changes = {}
        self.mode = "new"
        self.mode_preference = None
        self.selected_item = None
        self.base_profile = None
        self.base_source_bytes = None
        self.saved_name = "Mi teclado visual"
        self.switching_mode = False
        self.buttons = {}
        self.extra_keys = []
        self.captured_special = set()
        self.function_key_row = physical_keys.function_row(self.hardware_keys, symbols=self.base_symbols)
        self.show_keypad = physical_keys.inventory_has_numeric_keypad(self.hardware_inventory)
        # Separador redimensionable izquierda/derecha.
        root_paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        root_paned.set_wide_handle(True)
        root_paned.set_hexpand(True)
        root_paned.set_vexpand(True)
        self.add(root_paned)
        self.root_paned = root_paned
        self.source_items = load_xkb_sources(CURRENT_PROFILE, CONFIG / "profiles")
        self.source_items = uok_editor_merge_mate_gsettings_layouts(self.source_items)
        self.source_items = uok_editor_append_mate_system_sources(self.source_items)
        sidebar = self.build_sources_sidebar()
        sidebar.set_hexpand(True)
        sidebar.set_vexpand(True)
        root_paned.pack1(sidebar, resize=True, shrink=False)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        right.set_hexpand(True)
        right.set_vexpand(True)
        root_paned.pack2(right, resize=True, shrink=False)
        mode_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0, margin=8)
        mode_bar.get_style_context().add_class("linked")
        self.edit_mode_btn = Gtk.RadioButton.new_with_label_from_widget(None, "Editar configuración")
        self.new_mode_btn = Gtk.RadioButton.new_with_label_from_widget(self.edit_mode_btn, "Nueva configuración")
        for mode, btn in (("edit", self.edit_mode_btn), ("new", self.new_mode_btn)):
            btn.set_mode(False)
            mode_bar.pack_start(btn, False, False, 0)
            btn.connect("toggled", self.on_mode_toggle, mode)
        self.new_mode_btn.set_active(True)
        self.edit_mode_btn.set_sensitive(False)
        right.pack_start(mode_bar, False, False, 0)
        ime_btn = Gtk.Button(label="Métodos de entrada…")
        ime_btn.connect("clicked", self.open_ime)
        mode_bar.pack_end(ime_btn, False, False, 8)
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.set_margin_top(8)
        header.set_margin_bottom(8)
        header.set_margin_start(8)
        header.set_margin_end(8)
        right.pack_start(header, False, False, 0)
        geometry = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        geometry.set_margin_start(8)
        right.pack_start(geometry, False, False, 0)
        self.geometry_selector = Gtk.ComboBoxText()
        for code, label in physical_keys.GEOMETRIES.items():
            self.geometry_selector.append(code, label)
        self.geometry_selector.set_active_id(self.geometry)
        self.geometry_selector.connect("changed", self.on_geometry_change)
        geometry.pack_start(Gtk.Label(label="Geometría:"), False, False, 0)
        geometry.pack_start(self.geometry_selector, False, False, 0)
        self.keypad_toggle = Gtk.CheckButton(label="Teclado numérico")
        self.keypad_toggle.set_active(self.show_keypad)
        self.keypad_toggle.connect("toggled", self.on_keypad_toggle)
        geometry.pack_start(self.keypad_toggle, False, False, 0)
        geometry_hint = Gtk.Label(label=(
            "Fila F1…: orientativa; hardware no detectable" if self.hardware_keys is None
            else "Teclas anunciadas por el hardware; posición orientativa"))
        geometry_hint.set_xalign(0)
        geometry.pack_start(geometry_hint, True, True, 0)
        self.zoom = keyboard_zoom.KeyboardZoom(self.draw_keyboard)
        geometry.pack_end(self.zoom.controls, False, False, 0)
        self.base_label = Gtk.Label(label=f"Base: {self.include_name}")
        self.base_label.set_xalign(0)
        header.pack_start(self.base_label, False, False, 0)
        name_label = Gtk.Label(label="Nombre:")
        header.pack_start(name_label, False, False, 0)
        self.name_entry = Gtk.Entry()
        self.name_entry.set_text("Mi teclado visual")
        self.name_entry.set_hexpand(True)
        self.name_entry.connect("changed", lambda *_: self.update_save_button())
        header.pack_start(self.name_entry, True, True, 0)
        add_btn = Gtk.Button(label="Añadir tecla física…")
        add_btn.connect("clicked", self.on_add_physical_key)
        header.pack_start(add_btn, False, False, 0)
        export_btn = Gtk.Button(label="Exportar XKB…")
        export_btn.connect("clicked", self.on_export_xkb)
        header.pack_start(export_btn, False, False, 0)
        self.save_btn = Gtk.Button(label="Añadir configuración")
        self.save_btn.get_style_context().add_class("suggested-action")
        self.save_btn.connect("clicked", self.on_save)
        header.pack_start(self.save_btn, False, False, 0)
        # Separador redimensionable teclado/atajos.
        right_paned = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL)
        right_paned.set_wide_handle(True)
        right_paned.set_hexpand(True)
        right_paned.set_vexpand(True)
        right.pack_start(right_paned, True, True, 0)
        self.right_paned = right_paned
        scrolled = Gtk.ScrolledWindow()
        self.zoom.bind(scrolled)
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_hexpand(True)
        scrolled.set_vexpand(True)
        self.keyboard_outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.keyboard_outer.set_hexpand(True)
        self.keyboard_outer.set_vexpand(True)
        self.keyboard_outer.set_halign(Gtk.Align.CENTER)
        self.keyboard_outer.set_valign(Gtk.Align.CENTER)
        self.keyboard_frame, self.keyboard_box = keyboard_view.new_frame()
        self.keyboard_outer.pack_start(self.keyboard_frame, False, False, 0)
        try:
            scrolled.add_with_viewport(self.keyboard_outer)
        except AttributeError:
            scrolled.add(self.keyboard_outer)
        self.shortcut_slot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.shortcut_panel = None
        self.shortcut_profile_id = None
        self.connect("delete-event", lambda *_: not self.can_leave_edits())
        right_paned.pack1(scrolled, resize=True, shrink=True)
        right_paned.pack2(self.shortcut_slot, resize=True, shrink=True)
        self.show_shortcuts(None, self.include_name)
        # Posiciones iniciales tras mostrar la ventana. Si se ponen antes,
        # GTK puede ignorarlas porque todavía no conoce el tamaño real.
        def set_initial_paned_positions():
            root_paned.set_position(150)
            allocation = right_paned.get_allocation()
            if allocation.height > 0:
                right_paned.set_position(max(220, allocation.height - 265))
            else:
                right_paned.set_position(445)
            return False
        Gdk.threads_add_idle(0, set_initial_paned_positions)
        self.draw_keyboard()
        self.select_source(self.owned_sources.get(include_to_source_id(self.include_name), self.include_name))
        self.show_all()

    def build_sources_sidebar(self):
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        outer.get_style_context().add_class("uok-sidebar")
        outer.set_size_request(140, -1)
        outer.set_hexpand(False)
        outer.set_vexpand(True)
        outer.set_margin_top(10)
        outer.set_margin_bottom(10)
        outer.set_margin_start(8)
        outer.set_margin_end(8)
        title = Gtk.Label(label="Fuentes de entrada")
        title.get_style_context().add_class("uok-sidebar-title")
        title.set_xalign(0)
        outer.pack_start(title, False, False, 0)
        self.sources_search = Gtk.SearchEntry()
        self.sources_search.set_placeholder_text("Buscar…")
        self.sources_search.connect("search-changed", self.on_sources_search_changed)
        outer.pack_start(self.sources_search, False, False, 0)
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_hexpand(True)
        scrolled.set_vexpand(True)
        outer.pack_start(scrolled, True, True, 0)
        self.sources_list = Gtk.ListBox()
        self.sources_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.select_handler = self.sources_list.connect("row-selected", self.on_source_row_selected)
        scrolled.add(self.sources_list)
        self.rebuild_sources_list()
        return outer

    def source_matches_filter(self, item, query):
        if not query:
            return True
        haystack = " ".join([item.get("section",""),item.get("label",""),item.get("description",""),item.get("source_id", ""),item.get("include","")]).lower()
        return query.lower() in haystack

    def make_section_row(self, title):
        row = Gtk.ListBoxRow()
        row.set_selectable(False)
        row.set_activatable(False)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(10)
        box.set_margin_bottom(5)
        box.set_margin_start(6)
        box.set_margin_end(6)
        sep = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        sep.get_style_context().add_class("uok-source-separator")
        sep.set_size_request(-1, 2)
        box.pack_start(sep, False, False, 0)
        label_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        label_box.get_style_context().add_class("uok-source-section-box")
        label_box.set_margin_top(2)
        label = Gtk.Label(label=title)
        label.get_style_context().add_class("uok-source-section")
        label.set_xalign(0)
        label.set_margin_top(4)
        label.set_margin_bottom(4)
        label.set_margin_start(8)
        label.set_margin_end(8)
        label_box.pack_start(label, True, True, 0)
        box.pack_start(label_box, False, False, 0)
        row.add(box)
        return row

    def make_source_row(self, item):
        row = Gtk.ListBoxRow()
        row.uok_source_item = item
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(10)
        box.set_margin_end(10)
        label = Gtk.Label(label=item.get("label", ""))
        label.set_xalign(0)
        label.set_ellipsize(3)
        box.pack_start(label, False, False, 0)
        description = item.get("description", "") or item.get("include", "")
        if description:
            sub = Gtk.Label(label=description)
            sub.get_style_context().add_class("uok-source-description")
            sub.set_xalign(0)
            sub.set_ellipsize(3)
            box.pack_start(sub, False, False, 0)
        row.add(box)
        return row

    def rebuild_sources_list(self):
        try:
            self.source_items = uok_editor_merge_mate_gsettings_layouts(self.source_items)
        except Exception:
            pass
        profiles = profile_store.load_profiles()
        native = [("xkb", i["source_id"]) for i in self.source_items if i.get("section") != "UOK"]
        _, grouped = profile_inventory.grouped_sources(native, profiles)
        self.owned_sources = {source[2]: profile["id"] for profile, source in grouped if source}
        for child in list(self.sources_list.get_children()):
            self.sources_list.remove(child)
        query = self.sources_search.get_text().strip() if hasattr(self, "sources_search") else ""
        sections = ["UOK", "Añadidas del sistema", "Added to system", "Others"]
        for section in sections:
            items = [item
                for item in self.source_items
                if item.get("section") == section and self.source_matches_filter(item, query)
                and (section == "UOK" or item["source_id"] not in self.owned_sources)]
            if not items:
                continue
            self.sources_list.add(self.make_section_row(section))
            for item in items:
                self.sources_list.add(self.make_source_row(item))
        self.sources_list.show_all()

    def on_sources_search_changed(self, _entry):
        self.rebuild_sources_list()

    def on_source_row_selected(self, _listbox, row):
        if row is None:
            return
        item = getattr(row, "uok_source_item", None)
        if not item:
            return
        if not self.load_source_item(item):
            self.select_source(self.shortcut_profile_id or self.include_name, silent=True)

    def select_source(self, name, silent=False):
        if silent:
            self.sources_list.handler_block(self.select_handler)
        try:
            target = next((r for r in self.sources_list.get_children()
                           if hasattr(r, "uok_source_item") and
                           name in (r.uok_source_item.get("source_id"), r.uok_source_item.get("include"))), None)
            if target is not None:
                self.sources_list.select_row(target)
            else:
                self.sources_list.unselect_all()
        finally:
            if silent:
                self.sources_list.handler_unblock(self.select_handler)

    def open_ime(self, _button):
        from uok_backends import ime_editor
        ime_editor.show(self)

    def update_save_button(self):
        if not hasattr(self, "save_btn"):
            return
        editing = self.mode == "edit"
        self.save_btn.set_label("Guardar configuración" if editing else "Añadir configuración")
        dirty = (self.changes != self.saved_changes or self.layout_name() != self.saved_name or
                 bool(self.shortcut_panel and self.shortcut_panel.dirty))
        self.save_btn.set_sensitive(bool(self.name_entry.get_text().strip()) and
                                    (not editing or (self.base_profile is not None and dirty)))

    def sync_mode_buttons(self):
        self.switching_mode = True
        try:
            self.edit_mode_btn.set_sensitive(self.base_profile is not None)
            (self.edit_mode_btn if self.mode == "edit" else self.new_mode_btn).set_active(True)
        finally:
            self.switching_mode = False

    def on_mode_toggle(self, button, mode):
        if self.switching_mode or not button.get_active() or not self.selected_item or mode == self.mode:
            return
        previous = self.mode_preference
        self.mode_preference = mode
        if not self.load_source_item(self.selected_item):
            self.mode_preference = previous
            self.sync_mode_buttons()

    def load_source_item(self, item):
        include = item.get("include", "") or item.get("source_id", "") or item.get("id", "")
        kind = item.get("kind", "")
        is_uok_item = item.get("section") == "UOK" or kind in {"uok","imported-profile","visual-profile"}
        text = ""
        # Para perfiles UOK/importados no basta con leer el archivo crudo:
        # suele ser un wrapper con include "...", y puede contener pocas o
        # ninguna tecla redefinida. Compilamos primero el layout completo.
        profile_id = item.get("source_id") if is_uok_item else None
        profile = None
        source_bytes = None
        if is_uok_item:
            profile = next((p for p in profile_store.load_profiles(CONFIG / "profiles")
                            if p.get("id") == profile_id), None)
            if profile:
                try:
                    source_bytes = user_xkb.read_file(Path(profile["xkb_file"]))
                    text = layout_preview.compile_profile(profile)
                except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                    self.message("No se pudo compilar la distribución UOK", str(exc), Gtk.MessageType.ERROR)
                    return False
            elif item.get("xkb_file"):
                try:
                    text = layout_preview.compile_layout(include, original=item["xkb_file"])
                except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                    self.message("No se pudo compilar la distribución local", str(exc), Gtk.MessageType.ERROR)
                    return False
        elif include:
            text = xkb_dump_from_include(include)
        if not text:
            self.message("No se pudo cargar la fuente",item.get("label",include),Gtk.MessageType.ERROR)
            return
        parsed = parse_key_symbols(text)
        if not parsed:
            self.message("No se pudieron leer las teclas","La fuente se ha cargado, pero no se han encontrado símbolos XKB editables.",Gtk.MessageType.ERROR)
            return
        if not self.can_leave_edits():
            return False
        self.shortcut_profile_id = profile_id
        self.selected_item = item
        self.base_profile = profile
        self.base_source_bytes = source_bytes
        self.mode = "edit" if profile and self.mode_preference != "new" else "new"
        self.sync_mode_buttons()
        self.base_keymap = text
        self.base_symbols = parsed
        self.layout_keycodes = parse_keycodes(text)
        self.keycode_to_name = physical_keys.session_keycodes()
        self.positions = physical_keys.visible_positions(
            self.layout_keycodes, self.base_symbols, self.hardware_keys, self.captured_positions,
            self.geometry)
        self.layout_rows = layout_rows(self.positions, physical_keys.row_geometry(self.geometry, self.positions))
        self.function_key_row = physical_keys.function_row(self.hardware_keys, self.captured_special, symbols=self.base_symbols)
        self.include_name = include
        self.changes.clear()
        self.saved_changes.clear()
        self.buttons.clear()
        label = item.get("label") or include
        self.saved_name = (profile["name"] if self.mode == "edit" else
                           label + " (copia nueva)")
        self.name_entry.set_text(self.saved_name)
        self.show_shortcuts(profile_id, label)
        self.update_save_button()
        self.base_label.set_text(f"Base: {self.include_name}")
        self.draw_keyboard()
        return True

    def base_for_code(self, code):
        base = list(self.base_symbols.get(code, []))[:4]
        if code in physical_keys.KEYPAD_CODES - {"NMLK"} and len(base) == 1:
            base.append(base[0])
        while len(base) < 4:
            base.append("NoSymbol")
        return base

    def symbols_for_code(self, code):
        base = self.base_for_code(code)
        return self.changes.get(code, base)

    def entry_values_for_code(self, code):
        # Keep keypad keysyms distinct from the ordinary number row.
        return [s if s.startswith("KP_") else keysym_to_text(s)
                for s in self.symbols_for_code(code)]

    def sync_shortcut_geometry(self):
        if getattr(self, "shortcut_panel", None):
            self.shortcut_panel.set_positions(self.positions, functions=self.function_key_row,
                                             keypad=self.show_keypad, original_symbols=self.base_symbols,
                                             captured=self.captured_special, geometry=physical_keys.row_geometry(self.geometry, self.positions))

    def on_geometry_change(self, selector):
        self.geometry = selector.get_active_id() or "auto"
        self.positions = physical_keys.visible_positions(
            self.layout_keycodes, self.base_symbols, self.hardware_keys, self.captured_positions,
            self.geometry)
        # Do not discard edits if the selected template hides their keys.
        self.layout_rows = layout_rows(self.positions, physical_keys.row_geometry(self.geometry, self.positions))
        self.sync_shortcut_geometry()
        self.draw_keyboard()

    def on_keypad_toggle(self, button):
        self.show_keypad = button.get_active()
        self.sync_shortcut_geometry()
        self.draw_keyboard()

    def draw_keyboard(self):
        for child in list(self.keyboard_box.get_children()):
            self.keyboard_box.remove(child)
        self.buttons.clear()
        keyboard_view.populate(self.keyboard_box, self.layout_rows, self.function_key_row,
                               self.show_keypad, self.zoom, self.make_key_button)
        function_codes = {c for c, _, _ in self.function_key_row}
        additional_items = [(code, code, 1.2) for code in self.extra_keys
                            if code not in function_codes and
                            (not self.show_keypad or code not in physical_keys.KEYPAD_CODES)]
        visible_codes = {code for row in self.layout_rows for code, _, _ in row} | function_codes
        if self.show_keypad:
            visible_codes |= physical_keys.KEYPAD_CODES
        listed = {code for code, _, _ in additional_items}
        additional_items.extend((code, physical_keys.display(code), 1.2) for code in sorted(self.changes)
                                if code not in visible_codes and code not in listed)
        if additional_items:
            self.keyboard_box.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 4)
            label = Gtk.Label(label="Teclas adicionales del mapa XKB")
            label.set_xalign(0)
            label.get_style_context().add_class("uok-additional-title")
            self.keyboard_box.pack_start(label, False, False, 0)
            keyboard_view.append_rows(self.keyboard_box,
                                      physical_keys.wrap_key_items(additional_items, self.layout_rows),
                                      self.zoom, self.make_key_button)
        self.keyboard_box.show_all()

    def make_key_button(self, code, fallback):
        btn = Gtk.Button()
        btn.get_style_context().add_class("uok-keycap")
        btn.set_vexpand(False)
        btn.set_hexpand(False)
        btn.set_label(self.button_label(code, fallback))
        btn.set_tooltip_text(self.key_tooltip(code))
        btn.connect("clicked", self.on_edit_key, code)
        self.buttons[code] = (btn, fallback)
        return btn

    def function_symbols(self, code):
        return self.changes.get(code, self.base_symbols.get(code, ()))

    def key_tooltip(self, code):
        if code in {item[0] for item in self.function_key_row}:
            return physical_keys.function_key_tooltip(code, self.function_symbols(code),
                advertised=self.hardware_keys, captured=code in self.captured_special)
        return " / ".join(self.symbols_for_code(code))

    def button_label(self, code, fallback):
        if code in {item[0] for item in self.function_key_row}:
            return physical_keys.function_key_legend(code, self.function_symbols(code))
        symbols = self.symbols_for_code(code)
        if code in physical_keys.KEYPAD_CODES and (
                all(s.startswith("KP_") or s in {"NoSymbol", "Num_Lock"} for s in symbols)):
            return fallback
        if not any(s not in {"NoSymbol", "VoidSymbol", ""} for s in symbols):
            return fallback
        return keycap_symbol(symbols, fallback)

    def refresh_button(self, code):
        self.update_save_button()
        if code in self.buttons:
            btn, fallback = self.buttons[code]
            btn.set_label(self.button_label(code, fallback))
            btn.set_tooltip_text(self.key_tooltip(code))

    def on_edit_key(self, _button, code):
        special = physical_keys.is_function(code) or physical_keys.media_position(code, self.base_symbols.get(code, ()))
        if special and code not in (physical_keys.native_special_editability((code,)) or ()):
            self.message("Tecla de función no editable por este backend",
                         self.key_tooltip(code) + "\n\nXKB no conserva una modificación directa con el orden normal del mapa. "
                         "No se modificará el controlador ni el sistema.",
                         Gtk.MessageType.INFO)
            return
        dialog = EditKeyDialog(self, code, self.entry_values_for_code(code))
        try:
            while True:
                response = dialog.run()
                if response != Gtk.ResponseType.OK:
                    break
                try:
                    new_symbols = normalized_symbols_for_values(dialog.values())
                except ValueError as exc:
                    error_dialog = Gtk.MessageDialog(
                        transient_for=dialog,
                        flags=Gtk.DialogFlags.MODAL,
                        message_type=Gtk.MessageType.ERROR,
                        buttons=Gtk.ButtonsType.OK,
                        text="Valor de tecla no válido",
                    )
                    error_dialog.format_secondary_text(str(exc))
                    error_dialog.run()
                    error_dialog.destroy()
                    continue
                base = self.base_for_code(code)
                if special and new_symbols != base:
                    try:
                        layout_preview.verify_special_edit(
                            self.build_xkb("UOK validation", changes={**self.changes, code: new_symbols}),
                            code, new_symbols, self.base_symbols.get(code, ()))
                    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                        self.message("Cambio no verificable", str(exc), Gtk.MessageType.WARNING)
                        continue
                if (code in physical_keys.KEYPAD_CODES - {"NMLK"} and new_symbols != base
                        and any(s != "NoSymbol" for s in new_symbols[2:])):
                    try:
                        layout_preview.verify_keypad_edit(
                            self.build_xkb("UOK validation", changes={**self.changes, code: new_symbols}),
                            code, new_symbols)
                    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                        self.message("Cambio no verificable", str(exc), Gtk.MessageType.WARNING)
                        continue
                if new_symbols == base:
                    self.changes.pop(code, None)
                else:
                    self.changes[code] = new_symbols
                self.refresh_button(code)
                break
        finally:
            dialog.destroy()

    def on_add_physical_key(self, _button):
        self.keycode_to_name = physical_keys.session_keycodes()
        if not self.keycode_to_name:
            self.message("No se pudo leer el mapa de teclas de la sesión",
                         "No se inferirá una posición física a partir del carácter escrito.",
                         Gtk.MessageType.WARNING)
            return
        dialog = CaptureKeyDialog(self, self.keycode_to_name)
        response = dialog.run()
        code = dialog.detected
        dialog.destroy()
        if response == Gtk.ResponseType.OK and code:
            if physical_keys.is_function(code) or physical_keys.media_position(code, self.base_symbols.get(code, ())):
                if code not in (physical_keys.native_special_editability((code,)) or ()):
                    self.message("No se puede añadir esta tecla",
                                 f"<{code}> no admite una edición XKB verificada con el backend actual.",
                                 Gtk.MessageType.INFO)
                    return
                self.captured_special.add(code)
                self.function_key_row = physical_keys.function_row(self.hardware_keys, self.captured_special, symbols=self.base_symbols)
                self.sync_shortcut_geometry()
                self.draw_keyboard()
                return
            if code in physical_keys.KEYPAD_CODES:
                self.keypad_toggle.set_active(True)
                self.draw_keyboard()
                return
            if physical_keys.is_alphanumeric(code):
                self.captured_positions.add(code)
            known = {c for row in self.layout_rows for c, _, _ in row}
            known.update(c for c, _, _ in self.function_key_row)
            if code not in known and code not in self.extra_keys:
                if physical_keys.is_alphanumeric(code):
                    self.positions = self.positions | {code}
                    self.layout_rows = layout_rows(self.positions, physical_keys.row_geometry(self.geometry, self.positions))
                    self.sync_shortcut_geometry()
                else:
                    self.extra_keys.append(code)
                self.buttons.clear()
                self.draw_keyboard()
            elif code in self.buttons:
                self.refresh_button(code)

    def layout_name(self):
        return self.name_entry.get_text().strip() or "Mi teclado visual"

    def build_xkb(self, name, *, changes=None):
        changes = self.changes if changes is None else changes
        lines = [f'    name[Group1] = {json.dumps(name, ensure_ascii=False)};','']
        for code in sorted(changes):
            symbols = changes[code]
            if (code in physical_keys.KEYPAD_CODES - {"NMLK"} and
                    any(s != "NoSymbol" for s in symbols[2:])):
                lines.append("    " + layout_preview.keypad_declaration(code, symbols))
            else:
                lines.append(f'    override key <{code}> {{ [ {", ".join(symbols[:4])} ] }};')
        if self.base_source_bytes is not None:
            try:
                return layout_preview.edit_symbols_source(self.base_source_bytes.decode("utf-8"), lines)
            except ValueError:
                if self.mode == "edit":
                    raise
        return "\n".join(['default partial alphanumeric_keys modifier_keys',
                          'xkb_symbols "basic" {', f'    include "{self.include_name}"',
                          *lines, '};', ''])

    def message(self, title, text, kind=Gtk.MessageType.INFO):
        dialog = Gtk.MessageDialog(transient_for=self,flags=0,message_type=kind,buttons=Gtk.ButtonsType.OK,text=title)
        dialog.format_secondary_text(text)
        dialog.run()
        dialog.destroy()

    def on_export_xkb(self, _button):
        name = self.layout_name()
        try:
            content = self.build_xkb(name)
        except (ValueError, OSError) as exc:
            self.message("No se pudo exportar la distribución", str(exc), Gtk.MessageType.ERROR)
            return
        chooser = Gtk.FileChooserDialog(title="Exportar archivo XKB",transient_for=self,action=Gtk.FileChooserAction.SAVE)
        chooser.add_buttons("Cancelar", Gtk.ResponseType.CANCEL, "Exportar", Gtk.ResponseType.OK)
        chooser.set_do_overwrite_confirmation(True)
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_") or "uok-layout"
        chooser.set_current_name(safe + ".xkb")
        response = chooser.run()
        filename = chooser.get_filename()
        chooser.destroy()
        if response == Gtk.ResponseType.OK and filename:
            Path(filename).write_text(content, encoding="utf-8")
            self.message("XKB exportado", filename)

    def can_leave_edits(self):
        pending = []
        if self.changes != self.saved_changes:
            pending.append("distribución")
        if self.shortcut_panel and self.shortcut_panel.dirty:
            pending.append("atajos")
        if self.layout_name() != self.saved_name:
            pending.append("nombre")
        return (not pending or shortcut_editor.message(
            self, "¿Descartar los cambios sin guardar de " + " y ".join(pending) + "?",
            True, "Descartar"))

    def show_shortcuts(self, profile_id, name):
        for child in self.shortcut_slot.get_children():
            child.destroy()
        self.shortcut_panel = None
        profile = next((p for p in profile_store.load_profiles() if p["id"] == profile_id), None)
        try:
            panel = shortcut_editor.ShortcutPanel(self, profile, name, lambda: self.on_save(None),
                                                  positions=self.positions, functions=self.function_key_row,
                                                  keypad=self.show_keypad, original_symbols=self.base_symbols,
                                                  original_keymap=self.base_keymap, hardware=self.hardware_keys,
                                                  captured=self.captured_special, geometry=physical_keys.row_geometry(self.geometry, self.positions),
                                                  show_save=self.mode == "edit", on_change=self.update_save_button)
            self.shortcut_panel = panel
            self.shortcut_slot.pack_start(panel, True, True, 0)
        except (ValueError, user_xkb.PublicationError, KeyError) as exc:
            self.shortcut_slot.add(Gtk.Label(label=str(exc), wrap=True))
        self.shortcut_slot.show_all()

    def on_save(self, _button):
        panel = self.shortcut_panel
        name = self.layout_name()
        if self.mode == "edit":
            return self.save_existing(name)
        try:
            content = self.build_xkb(name)
        except (ValueError, OSError) as exc:
            self.message("No se pudo preparar la distribución", str(exc), Gtk.MessageType.ERROR)
            return
        temp_dir = Path(tempfile.mkdtemp(prefix="uok-visual-"))
        xkb_file = temp_dir / "symbols"
        xkb_file.write_text(content, encoding="utf-8")
        local_uok = Path(__file__).resolve().with_name("uok")
        if local_uok.exists():
            cmd = [sys.executable, str(local_uok), "import", "--name", name, "--xkb", str(xkb_file)]
        else:
            cmd = ["uok", "import", "--name", name, "--xkb", str(xkb_file)]
        cmd.append("--print-id")
        if panel and (panel.dirty or panel.data["rules"] or panel.data["reference"] != "original"):
            options = temp_dir / "shortcuts.json"
            options.write_text(json.dumps(panel.data), encoding="utf-8")
            cmd.extend(["--shortcuts", str(options)])
        try:
            result = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as exc:
            self.message("No se pudo importar", str(exc), Gtk.MessageType.ERROR)
            return
        finally:
            import shutil
            shutil.rmtree(temp_dir)
        if result.returncode != 0:
            self.message("No se pudo importar", (result.stderr or result.stdout).strip()
                         or "Error desconocido", Gtk.MessageType.ERROR)
            return
        created = result.stdout.strip()
        self.finish_save(created, result.stderr.strip() or created)

    def save_existing(self, name):
        panel = self.shortcut_panel
        if not panel or not panel.profile or self.mode != "edit":
            return
        profile = panel.profile
        try:
            changed = self.changes != self.saved_changes
            symbols = self.build_xkb(name).encode("utf-8") if changed else None
            from uok_backends import system_sources
            with tempfile.TemporaryDirectory(prefix="uok-edit-check-") as directory:
                candidate = Path(directory) / "symbols"
                candidate.write_bytes(symbols if symbols is not None else self.base_source_bytes)
                profile_store.validate_new_configuration(name, candidate, profile_store.load_profiles(),
                    system_sources.current_sources(), panel.data, exclude_id=profile["id"])
            configured = shortcut_editor.b.save(profile, panel.data, profile_store.PROFILES,
                name=name, symbols=symbols, expected_symbols=self.base_source_bytes,
                symbols_dirs=(profile_store.USER_XKB, profile_store.XKB_DIR))
        except (ValueError, KeyError, OSError, subprocess.TimeoutExpired, user_xkb.PublicationError) as exc:
            self.message("No se pudo guardar la configuración", str(exc), Gtk.MessageType.ERROR)
            return
        self.finish_save(profile["id"], "Configuración actualizada. Selecciónala para aplicar los cambios."
                         if configured else "Configuración actualizada.")

    def finish_save(self, created, detail):
        panel = self.shortcut_panel
        self.mode_preference = "edit"
        self.saved_name = self.layout_name()
        # Clear the saved working state before selecting the new profile.
        self.saved_changes = {code: list(values) for code, values in self.changes.items()}
        if panel:
            panel.original = shortcut_editor.b.decode(panel.data)
        self.source_items = load_xkb_sources(CURRENT_PROFILE, CONFIG / "profiles")
        self.sources_search.set_text("")
        self.rebuild_sources_list()
        self.select_source(created)
        self.message("Configuración guardada", detail)


def show_layout_preview(profile_id=None, source=None):
    if profile_id:
        profile = next((p for p in profile_store.load_profiles(CONFIG / "profiles")
                        if p.get("id") == profile_id), None)
        if not profile:
            raise ValueError("UOK profile not found")
        text = layout_preview.compile_profile(profile, published=True)
        title = profile.get("name", profile_id)
    else:
        text = layout_preview.compile_layout(source)
        title = source
    window = build_layout_preview(text, title)
    window.connect("destroy", Gtk.main_quit)
    window.show_all()
    Gtk.main()


def _configuration_details(outer, summary):
    """Readable metadata and explicit shortcut exceptions, in this window."""
    details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    outer.pack_start(details, False, False, 0)
    state = Gtk.Box(spacing=24)
    for label, value in (("IME", summary.ime), ("Teclado de referencia", summary.reference)):
        field = Gtk.Box(spacing=6)
        field.pack_start(Gtk.Label(label=label + ":", xalign=0), False, False, 0)
        text = Gtk.Label(label=value, xalign=0, selectable=True, wrap=True)
        field.pack_start(text, True, True, 0)
        state.pack_start(field, True, True, 0)
    details.pack_start(state, False, False, 0)
    heading = Gtk.Label(label="Cambios respecto a la referencia", xalign=0)
    heading.get_style_context().add_class("heading")
    details.pack_start(heading, False, False, 0)
    if summary.changes:
        model = Gtk.ListStore(str, str, str, str)
        for change in summary.changes:
            model.append((change.kind, change.trigger, change.target, change.status))
        view = Gtk.TreeView(model=model)
        for index, name in enumerate(("Tipo", "Combinación", "Destino", "Estado")):
            renderer = Gtk.CellRendererText()
            column = Gtk.TreeViewColumn(name, renderer, text=index)
            column.set_resizable(True)
            column.set_expand(index == 2)
            view.append_column(column)
        changes = Gtk.ScrolledWindow()
        changes.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        changes.set_min_content_height(min(160, 42 + 28 * len(summary.changes)))
        changes.add(view)
        details.pack_start(changes, False, False, 0)
    else:
        text = "No hay cambios personalizados." if summary.reference not in (
            "No verificado", "No verificable") else "No se pudieron comprobar los cambios."
        details.pack_start(Gtk.Label(label=text, xalign=0), False, False, 0)
    if summary.notes:
        note = Gtk.Label(label="\n".join(summary.notes), xalign=0, wrap=True, selectable=True)
        details.pack_start(note, False, False, 0)
    return details


def show_current_configuration():
    from uok_backends import configuration_view
    summary = configuration_view.current_snapshot(CONFIG)
    window = build_layout_preview(summary.keymap, summary.title, summary=summary)
    window.connect("destroy", Gtk.main_quit)
    window.show_all()
    Gtk.main()


def build_layout_preview(text, title, *, summary=None):
    """Build the real preview widgets without starting a nested GTK loop."""
    symbols = parse_key_symbols(text)
    if not symbols:
        if summary is None:
            raise ValueError("No XKB symbols found")
        window = Gtk.Window(title="Full configuration · UrOwnKeyboard")
        window.set_default_size(1100, 620)
        window.maximize()
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
        window.add(outer)
        outer.pack_start(Gtk.Label(label=title, xalign=0), False, False, 0)
        outer.pack_start(Gtk.Label(label="No se ha podido verificar el teclado activo.", wrap=True), True, True, 0)
        window.configuration_details = _configuration_details(outer, summary)
        return window
    codes = parse_keycodes(text)
    inventory = physical_keys.hardware_inventory()
    hardware = physical_keys.advertised_positions(inventory)
    positions = physical_keys.visible_positions(codes, symbols, hardware)
    functions = physical_keys.function_row(hardware, symbols=symbols)
    function_codes = {item[0] for item in functions}
    window = Gtk.Window(title=title + " · UrOwnKeyboard")
    window.set_default_size(1100, 620)
    window.maximize()
    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
    window.add(outer)
    toolbar = Gtk.Box(spacing=8)
    outer.pack_start(toolbar, False, False, 0)
    toolbar.pack_start(Gtk.Label(label=title, xalign=0), True, True, 0)
    scroll = Gtk.ScrolledWindow()
    outer.pack_start(scroll, True, True, 0)
    frame, canvas = keyboard_view.new_frame()
    scroll.add(frame)
    pad_toggle = Gtk.CheckButton(label="Teclado numérico")
    pad_toggle.set_active(physical_keys.inventory_has_numeric_keypad(inventory))
    toolbar.pack_start(pad_toggle, False, False, 0)
    def draw():
        for child in canvas.get_children():
            child.destroy()
        def key(code, fallback):
            if code in function_codes:
                btn = Gtk.Button(label=physical_keys.function_key_legend(code, symbols.get(code, ())))
                btn.set_tooltip_text(physical_keys.function_key_tooltip(code, symbols.get(code, ()),
                                                                       advertised=hardware))
                return btn
            values = [keysym_to_text(value) if value not in ("NoSymbol", "VoidSymbol") else ""
                      for value in symbols.get(code, ())[:4]]
            values += [""] * (4-len(values))
            label = "   ".join(values[1::2]) + "\n" + "   ".join(values[::2])
            if not any(values):
                label = fallback
            btn = Gtk.Button(label=label.strip() or fallback)
            btn.set_tooltip_text(code + ": " + " / ".join(symbols.get(code, ())))
            return btn
        keyboard_view.populate(canvas, layout_rows(positions, physical_keys.row_geometry("auto", positions)),
                               functions, pad_toggle.get_active(), zoom, key)
        canvas.show_all()
    zoom = keyboard_zoom.KeyboardZoom(draw)
    toolbar.pack_end(zoom.controls, False, False, 0)
    zoom.bind(scroll)
    pad_toggle.connect("toggled", lambda _: draw())
    draw()
    window.keyboard_box = canvas
    window.zoom = zoom
    window.keypad_toggle = pad_toggle
    if summary is not None:
        window.configuration_details = _configuration_details(outer, summary)
    return window


def main():
    css = b"""
    .uok-sidebar {background-color: @theme_base_color; border: 1px solid @borders; border-radius: 12px; padding: 8px;}
    .uok-sidebar-title {font-weight: bold; font-size: 115%;}
    .uok-source-section-box {background-color: alpha(@theme_fg_color, 0.06); border-radius: 6px;}
    .uok-source-section {font-weight: bold; opacity: 0.9;}
    .uok-source-separator {background-color: alpha(@theme_fg_color, 0.28); border-radius: 999px;}
    .uok-source-description {font-size: 85%; opacity: 0.65;}
    .uok-keyboard-frame {background-color: @theme_base_color; border: 1px solid @borders; border-radius: 12px; padding: 0px;}
    .uok-additional-title {margin-top: 4px; margin-bottom: 2px; font-weight: bold;}
    paned > separator {background-color: transparent; border: none; box-shadow: none;}
    paned.horizontal > separator {min-width: 6px;}
    paned.vertical > separator {min-height: 6px;}
    paned > separator:hover {background-color: transparent;}
    GtkPaned > separator,
    paned > separator {background-color: transparent; border: none; box-shadow: none;}
    GtkPaned.horizontal > separator,
    paned.horizontal > separator {min-width: 6px;}
    GtkPaned.vertical > separator,
    paned.vertical > separator {min-height: 6px;}
    GtkPaned > separator:hover,
    paned > separator:hover {background-color: transparent;}
    .uok-keycap {padding-top: 2px; padding-bottom: 2px; padding-left: 8px; padding-right: 8px;}
    """
    provider = Gtk.CssProvider()
    provider.load_from_data(css)
    screen = Gdk.Screen.get_default()
    if screen is not None:
        Gtk.StyleContext.add_provider_for_screen(screen,provider,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,)
    UokLayoutEditor()
    Gtk.main()

if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--ime":
        from uok_backends import ime_editor
        ime_editor.show()
    elif len(sys.argv) == 2 and sys.argv[1] == "--view-current":
        show_current_configuration()
    elif len(sys.argv) == 3 and sys.argv[1] in ("--view-profile", "--view-source"):
        try:
            show_layout_preview(profile_id=sys.argv[2] if sys.argv[1] == "--view-profile" else None,
                                source=sys.argv[2] if sys.argv[1] == "--view-source" else None)
        except (OSError, ValueError, user_xkb.PublicationError, subprocess.TimeoutExpired) as exc:
            dialog = Gtk.MessageDialog(message_type=Gtk.MessageType.ERROR,
                                       buttons=Gtk.ButtonsType.OK, text=str(exc))
            dialog.run()
            dialog.destroy()
    else:
        main()