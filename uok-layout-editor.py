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
from uok_backends import layout_preview, keyboard_zoom, gnome_wayland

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

# Geometry decoration is presentation only. Row membership comes from the
# shared XKB position model, not separate lists of letter positions.
_ROW_FRAMES = (
    ((("ESC", "Esc", 1.0),), (("BKSP", "⌫", 1.6),)),
    ((("TAB", "Tab", 1.4),), (("RTRN", "Enter", 1.5),)),
    ((("CAPS", "Caps", 1.7),), ()),
    ((("LFSH", "Shift", 1.25),), (("RTSH", "Shift", 1.8),)),
)
_BOTTOM_ROW = (("LCTL", "Ctrl", 1.25), ("LWIN", "Super", 1.25),
               ("LALT", "Alt", 1.25), ("SPCE", "Space", 5.5),
               ("RALT", "AltGr", 1.25), ("RWIN", "Super", 1.25),
               ("MENU", "Menu", 1.25), ("RCTL", "Ctrl", 1.25))
_EDITOR_LABELS = {"TLDE": "º", "AE11": "'", "AE12": "¡", "AD11": "`",
                  "AD12": "+", "AC10": "Ñ", "AC11": "´", "BKSL": "Ç",
                  "LSGT": "<", "AB10": "-"}


def layout_rows(positions, geometry="iso"):
    frames = list(_ROW_FRAMES)
    if geometry == "ansi":
        frames[1] = (frames[1][0], ())
        frames[2] = (frames[2][0], (("RTRN", "Enter", 2.15),))
        frames[3] = ((("LFSH", "Shift", 2.25),), frames[3][1])
    return [before + tuple((key, _EDITOR_LABELS.get(key, physical_keys.display(key)), 1.0)
                           for key in row) + after
            for row, (before, after) in zip(physical_keys.rows(positions, geometry), frames)] + [_BOTTOM_ROW]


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



KEY_BLOCK_RE = re.compile(r"key\s+<([^>]+)>\s*\{(.*?)\};", re.S)
KEY_SYMBOLS_RE = re.compile(r"\[([^\]]*)\]", re.S)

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
        if profile_type == "gnome-source":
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
    if profile and profile.get("type") == "gnome-source":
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
    out = {}
    for code, body in KEY_BLOCK_RE.findall(text or ""):
        matches = KEY_SYMBOLS_RE.findall(body)
        if not matches:
            continue
        # En dumps reales de xkbcomp puede aparecer:
        # key <AC10> { [ ntilde, Ntilde ] };
        # o:
        # key <AC10> { symbols[Group1]= [ odiaeresis, Odiaeresis ] };
        symbols_body = matches[-1]
        parts = []
        for p in symbols_body.replace("\n", " ").split(","):
            p = p.strip()
            if not p:
                continue
            if "=" in p:
                p = p.split("=", 1)[-1].strip()
            if p:
                parts.append(p)
        if parts:
            out[code] = parts[:4]
    return out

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
        for i, name in enumerate(LEVEL_NAMES):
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
        self.base_symbols = parse_key_symbols(text)
        self.layout_keycodes = parse_keycodes(text)
        self.keycode_to_name = physical_keys.session_keycodes()
        self.captured_positions = set()
        self.hardware_keys = physical_keys.hardware_positions()
        self.geometry = "auto"
        self.positions = physical_keys.visible_positions(self.layout_keycodes, self.base_symbols,
                                                        self.hardware_keys, geometry=self.geometry)
        self.layout_rows = layout_rows(self.positions, physical_keys.row_geometry(self.geometry, self.positions))
        self.include_name = xkb_include_from_current()
        self.changes = {}
        self.buttons = {}
        self.extra_keys = []
        self.captured_special = set()
        self.function_key_row = physical_keys.function_row(self.hardware_keys)
        self.show_keypad = physical_keys.has_numeric_keypad(self.hardware_keys)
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
        header.pack_start(self.name_entry, True, True, 0)
        add_btn = Gtk.Button(label="Añadir tecla física…")
        add_btn.connect("clicked", self.on_add_physical_key)
        header.pack_start(add_btn, False, False, 0)
        export_btn = Gtk.Button(label="Exportar XKB…")
        export_btn.connect("clicked", self.on_export_xkb)
        header.pack_start(export_btn, False, False, 0)
        save_btn = Gtk.Button(label="Añadir configuración")
        save_btn.connect("clicked", self.on_save)
        header.pack_start(save_btn, False, False, 0)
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
        self.keyboard_frame = Gtk.Frame()
        self.keyboard_frame.get_style_context().add_class("uok-keyboard-frame")
        self.keyboard_frame.set_shadow_type(Gtk.ShadowType.NONE)
        self.keyboard_frame.set_halign(Gtk.Align.CENTER)
        self.keyboard_frame.set_valign(Gtk.Align.CENTER)
        self.keyboard_frame.set_hexpand(False)
        self.keyboard_frame.set_vexpand(False)
        self.keyboard_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.keyboard_box.set_margin_top(14)
        self.keyboard_box.set_margin_bottom(14)
        self.keyboard_box.set_margin_start(14)
        self.keyboard_box.set_margin_end(14)
        self.keyboard_box.set_halign(Gtk.Align.START)
        self.keyboard_box.set_valign(Gtk.Align.START)
        self.keyboard_box.set_hexpand(False)
        self.keyboard_box.set_vexpand(False)
        self.keyboard_frame.add(self.keyboard_box)
        self.keyboard_outer.pack_start(self.keyboard_frame, False, False, 0)
        try:
            scrolled.add_with_viewport(self.keyboard_outer)
        except AttributeError:
            scrolled.add(self.keyboard_outer)
        self.shortcut_slot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.shortcut_panel = None
        self.shortcut_profile_id = None
        self.connect("delete-event", lambda *_: not self.can_leave_shortcuts())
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

    def load_source_item(self, item):
        include = item.get("include", "") or item.get("source_id", "") or item.get("id", "")
        kind = item.get("kind", "")
        is_uok_item = item.get("section") == "UOK" or kind in {"uok","imported-profile","visual-profile"}
        text = ""
        # Para perfiles UOK/importados no basta con leer el archivo crudo:
        # suele ser un wrapper con include "...", y puede contener pocas o
        # ninguna tecla redefinida. Compilamos primero el layout completo.
        profile_id = item.get("source_id") if is_uok_item else None
        if is_uok_item:
            profile = next((p for p in profile_store.load_profiles(CONFIG / "profiles")
                            if p.get("id") == profile_id), None)
            if profile:
                try:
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
        if not self.can_leave_shortcuts():
            return False
        self.shortcut_profile_id = profile_id
        self.base_symbols = parsed
        self.layout_keycodes = parse_keycodes(text)
        self.keycode_to_name = physical_keys.session_keycodes()
        self.positions = physical_keys.visible_positions(
            self.layout_keycodes, self.base_symbols, self.hardware_keys, self.captured_positions,
            self.geometry)
        self.layout_rows = layout_rows(self.positions, physical_keys.row_geometry(self.geometry, self.positions))
        self.function_key_row = physical_keys.function_row(self.hardware_keys, self.captured_special)
        self.include_name = include
        self.changes.clear()
        self.buttons.clear()
        self.show_shortcuts(profile_id, item.get("label") or include)
        self.base_label.set_text(f"Base: {self.include_name}")
        self.draw_keyboard()
        return True

    def base_for_code(self, code):
        base = list(self.base_symbols.get(code, []))[:4]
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

    def key_pixel_width(self, width):
        return self.zoom.px(int(54 * width) + 12)

    def row_pixel_width(self, row):
        if not row:
            return 0
        keys_width = sum(self.key_pixel_width(width) for _code, _fallback, width in row)
        spacing_width = self.zoom.px(6) * (len(row) - 1)
        return keys_width + spacing_width

    def max_main_keyboard_width(self):
        if not self.layout_rows:
            return 0
        return max(self.row_pixel_width(row) for row in self.layout_rows)

    def wrap_key_items(self, items, max_width):
        rows = []
        current = []
        current_width = 0
        for item in items:
            item_width = self.key_pixel_width(item[2])
            if current:
                candidate_width = current_width + self.zoom.px(6) + item_width
            else:
                candidate_width = item_width
            if current and candidate_width > max_width:
                rows.append(current)
                current = [item]
                current_width = item_width
            else:
                current.append(item)
                current_width = candidate_width
        if current:
            rows.append(current)
        return rows

    def make_row_box(self):
        h = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=self.zoom.px(6))
        h.set_halign(Gtk.Align.CENTER)
        h.set_valign(Gtk.Align.START)
        h.set_hexpand(False)
        h.set_vexpand(False)
        return h





























    def sync_shortcut_geometry(self):
        if getattr(self, "shortcut_panel", None):
            self.shortcut_panel.set_positions(self.positions, functions=self.function_key_row,
                                             keypad=self.show_keypad, original_symbols=self.base_symbols,
                                             geometry=physical_keys.row_geometry(self.geometry, self.positions))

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
        if self.function_key_row:
            for row in self.wrap_key_items(self.function_key_row, self.max_main_keyboard_width()):
                h = self.make_row_box()
                self.keyboard_box.pack_start(h, False, False, 0)
                for code, fallback, width in row:
                    self.add_key_button(h, code, fallback, width)
        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        body.pack_start(main, False, False, 0)
        self.keyboard_box.pack_start(body, False, False, 0)
        for row in self.layout_rows:
            h = self.make_row_box()
            main.pack_start(h, False, False, 0)
            for code, fallback, width in row:
                self.add_key_button(h, code, fallback, width)
        if self.show_keypad:
            pad = Gtk.Grid(column_spacing=6, row_spacing=6)
            pad.set_valign(Gtk.Align.START)
            body.pack_start(pad, False, False, 0)
            for code, fallback, col, row, width, height in physical_keys.KEYPAD:
                btn = self.make_key_button(code, fallback, width)
                btn.set_size_request(self.key_pixel_width(width), self.zoom.px(54 * height + 6 * (height - 1)))
                pad.attach(btn, col, row, width, height)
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
            for row in self.wrap_key_items(additional_items, self.max_main_keyboard_width()):
                h = self.make_row_box()
                self.keyboard_box.pack_start(h, False, False, 0)
                for code, fallback, width in row:
                    self.add_key_button(h, code, fallback, width)
        self.keyboard_box.show_all()

    def make_key_button(self, code, fallback, width):
        btn = Gtk.Button()
        btn.get_style_context().add_class("uok-keycap")
        self.zoom.style(btn, int(54 * width) + 12, 54)
        btn.set_vexpand(False)
        btn.set_hexpand(False)
        btn.set_label(self.button_label(code, fallback))
        btn.set_tooltip_text(" / ".join(self.symbols_for_code(code)))
        btn.connect("clicked", self.on_edit_key, code)
        self.buttons[code] = (btn, fallback)
        return btn

    def add_key_button(self, row_box, code, fallback, width):
        row_box.pack_start(self.make_key_button(code, fallback, width), False, False, 0)

    def button_label(self, code, fallback):
        symbols = self.symbols_for_code(code)
        if code in physical_keys.KEYPAD_CODES and (
                all(s.startswith("KP_") or s in {"NoSymbol", "Num_Lock"} for s in symbols)):
            return fallback
        if not any(s not in {"NoSymbol", "VoidSymbol", ""} for s in symbols):
            return fallback
        return keycap_symbol(symbols, fallback)

    def refresh_button(self, code):
        if code in self.buttons:
            btn, fallback = self.buttons[code]
            btn.set_label(self.button_label(code, fallback))
            btn.set_tooltip_text(" / ".join(self.symbols_for_code(code)))

    def on_edit_key(self, _button, code):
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
            if physical_keys.is_function(code):
                self.captured_special.add(code)
                self.function_key_row = physical_keys.function_row(self.hardware_keys, self.captured_special)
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

    def build_xkb(self, name):
        lines = ['default partial alphanumeric_keys modifier_keys','xkb_symbols "basic" {',f'    include "{self.include_name}"',
            f'    name[Group1] = "{name}";','',]
        for code in sorted(self.changes):
            symbols = self.symbols_for_code(code)
            lines.append(f'    key <{code}> {{ [ {", ".join(symbols[:4])} ] }};')
        lines.extend(['};', ''])
        return "\n".join(lines)

    def message(self, title, text, kind=Gtk.MessageType.INFO):
        dialog = Gtk.MessageDialog(transient_for=self,flags=0,message_type=kind,buttons=Gtk.ButtonsType.OK,text=title)
        dialog.format_secondary_text(text)
        dialog.run()
        dialog.destroy()

    def warn_if_no_changes(self):
        if self.changes:
            return True
        self.message("No hay cambios", "Edita una tecla o personaliza los atajos de la distribución.")
        return False

    def on_export_xkb(self, _button):
        if not self.warn_if_no_changes():
            return
        name = self.layout_name()
        content = self.build_xkb(name)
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

    def can_leave_shortcuts(self):
        return (not self.shortcut_panel or not self.shortcut_panel.dirty or
                shortcut_editor.message(self, "¿Descartar los cambios de atajos sin guardar?", True, "Descartar"))

    def show_shortcuts(self, profile_id, name):
        for child in self.shortcut_slot.get_children():
            child.destroy()
        self.shortcut_panel = None
        profile = next((p for p in profile_store.load_profiles() if p["id"] == profile_id), None)
        try:
            panel = shortcut_editor.ShortcutPanel(self, profile, name, lambda: self.on_save(None),
                                                  positions=self.positions, functions=self.function_key_row,
                                                  keypad=self.show_keypad, original_symbols=self.base_symbols,
                                             geometry=physical_keys.row_geometry(self.geometry, self.positions))
            self.shortcut_panel = panel
            self.shortcut_slot.pack_start(panel, True, True, 0)
        except (ValueError, user_xkb.PublicationError, KeyError) as exc:
            self.shortcut_slot.add(Gtk.Label(label=str(exc), wrap=True))
        self.shortcut_slot.show_all()

    def on_save(self, _button):
        panel = self.shortcut_panel
        if panel and panel.profile and panel.dirty and not self.changes:
            panel.save()
            return
        if not (panel and panel.dirty) and not self.warn_if_no_changes():
            return
        name = self.layout_name()
        content = self.build_xkb(name)
        temp_dir = Path(tempfile.mkdtemp(prefix="uok-visual-"))
        xkb_file = temp_dir / "symbols"
        xkb_file.write_text(content, encoding="utf-8")
        local_uok = Path(__file__).resolve().with_name("uok")
        if local_uok.exists():
            cmd = [sys.executable, str(local_uok), "import", "--name", name, "--xkb", str(xkb_file)]
        else:
            cmd = ["uok", "import", "--name", name, "--xkb", str(xkb_file)]
        if panel and (panel.dirty or panel.data["rules"] or panel.data["reference"] != "original"):
            options = temp_dir / "shortcuts.json"
            options.write_text(json.dumps(panel.data), encoding="utf-8")
            cmd.extend(["--shortcuts", str(options), "--print-id"])
        try:
            result = subprocess.run(cmd,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        finally:
            import shutil
            shutil.rmtree(temp_dir)
        if result.returncode == 0 and "--print-id" in cmd:
            created = result.stdout.strip()
            panel.original = shortcut_editor.b.decode(panel.data)
            self.source_items = load_xkb_sources(CURRENT_PROFILE, CONFIG / "profiles")
            self.sources_search.set_text("")
            self.rebuild_sources_list()
            self.select_source(created)
            self.message("Distribución guardada con sus atajos", created)
            return
        raw_lines = []
        for part in (result.stdout, result.stderr):
            if part:
                raw_lines.extend(line.strip() for line in part.splitlines() if line.strip())
        wayland_notice = any(
            "GNOME Wayland" in line or "logging out" in line or "cerrar sesión" in line
            for line in raw_lines
        )
        # Avoid showing the same Wayland warning twice: uok import may print it,
        # and the editor also needs to present it as a localized dialog.
        filtered_lines = [
            line for line in raw_lines
            if not ("GNOME Wayland" in line and ("logging out" in line or "cerrar sesión" in line))
        ]
        combined = "\n".join(filtered_lines)
        if result.returncode != 0:
            self.message("No se pudo importar", combined or "Error desconocido", Gtk.MessageType.ERROR)
            return
        if wayland_notice:
            base = combined or "Configuración importada correctamente."
            self.message(
                "Layout importado - GNOME Wayland",
                base + "\n\nSi es la primera vez que usas esta distribución en GNOME Wayland, cierra sesión y vuelve a entrar antes de probarla.",
                Gtk.MessageType.WARNING,
            )
        else:
            self.message("Layout importado", combined or "Configuración importada correctamente.")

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
    symbols = parse_key_symbols(text)
    if not symbols:
        raise ValueError("No XKB symbols found")
    codes = parse_keycodes(text)
    hardware = physical_keys.hardware_positions()
    positions = physical_keys.visible_positions(codes, symbols, hardware)
    window = Gtk.Window(title=title + " · UrOwnKeyboard")
    window.set_default_size(1100, 620)
    window.maximize()
    window.connect("destroy", Gtk.main_quit)
    outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
    window.add(outer)
    toolbar = Gtk.Box(spacing=8)
    outer.pack_start(toolbar, False, False, 0)
    toolbar.pack_start(Gtk.Label(label=title, xalign=0), True, True, 0)
    scroll = Gtk.ScrolledWindow()
    outer.pack_start(scroll, True, True, 0)
    canvas = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
    canvas.set_halign(Gtk.Align.CENTER)
    canvas.set_valign(Gtk.Align.CENTER)
    scroll.add(canvas)
    pad_toggle = Gtk.CheckButton(label="Teclado numérico")
    pad_toggle.set_active(physical_keys.has_numeric_keypad(hardware))
    toolbar.pack_start(pad_toggle, False, False, 0)
    def draw():
        for child in canvas.get_children():
            child.destroy()
        def key(code, fallback, w=1, h=1):
            values = [keysym_to_text(value) if value not in ("NoSymbol", "VoidSymbol") else ""
                      for value in symbols.get(code, ())[:4]]
            values += [""] * (4-len(values))
            label = "   ".join(values[1::2]) + "\n" + "   ".join(values[::2])
            if not any(values):
                label = fallback
            btn = Gtk.Button(label=label.strip() or fallback)
            btn.set_tooltip_text(code + ": " + " / ".join(symbols.get(code, ())))
            zoom.style(btn, int(58*w), int(52*h))
            return btn
        for row in [physical_keys.function_row(hardware)[i:i+12]
                    for i in range(0, len(physical_keys.function_row(hardware)), 12)]:
            line = Gtk.Box(spacing=zoom.px(4))
            canvas.pack_start(line, False, False, 0)
            for code, fallback, width in row:
                line.pack_start(key(code, fallback, width), False, False, 0)
        body = Gtk.Box(spacing=zoom.px(16))
        canvas.pack_start(body, False, False, 0)
        main = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=zoom.px(4))
        body.pack_start(main, False, False, 0)
        for row in layout_rows(positions, physical_keys.row_geometry("auto", positions)):
            line = Gtk.Box(spacing=zoom.px(4))
            main.pack_start(line, False, False, 0)
            for code, fallback, width in row:
                line.pack_start(key(code, fallback, width), False, False, 0)
        nav = Gtk.Grid(column_spacing=zoom.px(4), row_spacing=zoom.px(4))
        for code, fallback, x, y in (("INS", "Insert", 0, 0), ("HOME", "Home", 1, 0),
                                     ("PGUP", "PgUp", 2, 0), ("DELE", "Delete", 0, 1),
                                     ("END", "End", 1, 1), ("PGDN", "PgDn", 2, 1),
                                     ("UP", "↑", 1, 3), ("LEFT", "←", 0, 4),
                                     ("DOWN", "↓", 1, 4), ("RGHT", "→", 2, 4)):
            if code in symbols and (hardware is None or code in hardware):
                nav.attach(key(code, fallback), x, y, 1, 1)
        if nav.get_children():
            body.pack_start(nav, False, False, 0)
        if pad_toggle.get_active():
            pad = Gtk.Grid(column_spacing=zoom.px(4), row_spacing=zoom.px(4))
            body.pack_start(pad, False, False, 0)
            for code, fallback, x, y, w, h in physical_keys.KEYPAD:
                pad.attach(key(code, fallback, w, h), x, y, w, h)
        canvas.show_all()
    zoom = keyboard_zoom.KeyboardZoom(draw)
    toolbar.pack_end(zoom.controls, False, False, 0)
    zoom.bind(scroll)
    pad_toggle.connect("toggled", lambda _: draw())
    draw()
    window.show_all()
    Gtk.main()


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
    if len(sys.argv) == 3 and sys.argv[1] in ("--view-profile", "--view-source"):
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