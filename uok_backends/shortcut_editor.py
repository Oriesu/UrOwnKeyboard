"""Profile shortcut editor shared by the GTK application and CLI."""
import json
import subprocess
import time
from pathlib import Path
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk
from . import bindings as b, profile_store, user_xkb, physical_keys, keyboard_zoom, keyboard_view, layout_preview


def button(label, fn):
    widget = Gtk.Button(label=label)
    widget.connect("clicked", lambda *_: fn())
    return widget


def row(*widgets):
    box = Gtk.Box(spacing=6)
    for widget in widgets:
        box.pack_start(widget, isinstance(widget, Gtk.Entry), True, 0)
    return box


def combo(values):
    w = Gtk.ComboBoxText()
    for value in values:
        w.append_text(value)
    w.set_active(0)
    return w


def message(parent, text, ask=False, accept="Restablecer"):
    dialog = Gtk.MessageDialog(transient_for=parent, modal=True, text=str(text),
        message_type=Gtk.MessageType.QUESTION if ask else Gtk.MessageType.INFO,
        buttons=Gtk.ButtonsType.NONE if ask else Gtk.ButtonsType.OK)
    if ask:
        dialog.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        dialog.add_button(accept, Gtk.ResponseType.YES)
        dialog.set_default_response(Gtk.ResponseType.CANCEL)
    try:
        return dialog.run() == Gtk.ResponseType.YES
    finally:
        dialog.destroy()


class ShortcutPanel(Gtk.Box):
    """One working copy per selected layout. Persist only on explicit save."""
    def __init__(self, parent, profile=None, name="", create=None, positions=None,
                 functions=None, keypad=None, original_symbols=None, geometry=None,
                 original_keymap=None, hardware=None, captured=(), *, show_save=True, on_change=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        self.window = parent
        self.on_change = on_change
        self.profile = profile
        self.data = b.load(profile) if profile else b.decode(
            {"version": 2, "reference": "original", "rules": {}})
        self.original = b.decode(self.data)
        self.editing = None
        self.name = profile["name"] if profile else name + " (copia nueva)"
        self.save_btn = button("Guardar atajos" if profile else "Crear copia UOK…",
                               self.save if profile else create)
        self.save_btn.get_style_context().add_class("suggested-action")
        self.notebook = Gtk.Notebook()
        self.notebook.set_scrollable(True)
        self.notebook.set_tab_pos(Gtk.PositionType.TOP)
        if show_save:
            self.notebook.set_action_widget(self.save_btn, Gtk.PackType.END)
            self.save_btn.show()
        self.pack_start(self.notebook, True, True, 0)
        refs = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin=4)
        self.ref_search = Gtk.SearchEntry(placeholder_text="Buscar distribución de referencia o variante…")
        self.ref_label = Gtk.Label(xalign=0, ellipsize=3)
        refs.pack_start(row(self.ref_search, self.ref_label), False, False, 0)
        self.ref_items = Gtk.ListStore(str, str, str)
        self.ref_view = Gtk.TreeView(model=self.ref_items, headers_visible=False)
        self.ref_view.get_selection().set_mode(Gtk.SelectionMode.NONE)
        for i in range(3):
            col = Gtk.TreeViewColumn("", Gtk.CellRendererText(), text=i)
            col.set_expand(i == 1)
            self.ref_view.append_column(col)
        self.ref_view.connect("row-activated", self.select_reference)
        self.ref_view.set_activate_on_single_click(True)
        self.ref_view.set_enable_search(False)
        self.ref_search.connect("search-changed", self.filter_references)
        ref_scroll = Gtk.ScrolledWindow()
        ref_scroll.add(self.ref_view)
        refs.pack_start(ref_scroll, True, True, 0)
        self.notebook.append_page(refs, Gtk.Label(label="Referencia"))
        rules = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin=4)
        rules.pack_start(row(button("Añadir atajo…", self.edit_rule)), False, False, 0)
        self.rules = self.listbox(rules)
        self.notebook.append_page(rules, Gtk.Label(label="Personalizados"))
        actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin=4)
        self.search = Gtk.SearchEntry(placeholder_text="Buscar acción o atajo")
        self.category = combo(["Todas"] + list(dict.fromkeys(x[0] for x in b.CATALOG.values())))
        actions.pack_start(row(self.search, self.category, button("Restablecer categoría", self.reset_category)), False, False, 0)
        self.search.connect("search-changed", self.refresh)
        self.category.connect("changed", self.refresh)
        self.actions = self.listbox(actions)
        self.notebook.append_page(actions, Gtk.Label(label="Acciones"))
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin=4)
        self.mods = [Gtk.ToggleButton(label=name) for name in ("Ctrl", "Alt", "Super", "Shift", "AltGr")]
        self.mods[0].set_active(True)
        self.caps_preview = Gtk.ToggleButton(label="Caps")
        self.num_preview = Gtk.ToggleButton(label="Num")
        self.caps_preview.set_tooltip_text("Simular Caps Lock en la vista; no modifica el sistema ni el atajo")
        self.num_preview.set_tooltip_text("Simular Num Lock en la vista; no modifica el sistema ni el atajo")
        controls = row(*self.mods, self.caps_preview, self.num_preview,
                       button("Restablecer capa…", self.reset_selected_layer))
        self.zoom = keyboard_zoom.KeyboardZoom(self.redraw_geometry)
        controls.pack_end(self.zoom.controls, False, False, 0)
        page.pack_start(controls, False, False, 0)
        page.pack_start(scroll, True, True, 0)
        self.zoom.bind(scroll)
        frame, self.key_grid = keyboard_view.new_frame()
        self.keys = {}
        inventory = physical_keys.hardware_inventory() if functions is None or keypad is None else None
        self.hardware_keys = physical_keys.advertised_positions(inventory) if functions is None or keypad is None else hardware
        self.captured = set(captured)
        if profile and original_keymap is None and original_symbols is None:
            try:
                original_keymap = layout_preview.compile_profile(profile)
            except (OSError, ValueError, user_xkb.PublicationError, subprocess.TimeoutExpired):
                original_keymap = None
        self.original_keymap = original_keymap
        self.original_symbols = (layout_preview.parse_symbols(original_keymap)
                                 if original_symbols is None else original_symbols)
        self.set_positions(physical_keys.visible_positions(
                               physical_keys.parse_keycodes(original_keymap), self.original_symbols, self.hardware_keys)
                           if positions is None else positions,
                           refresh=False, functions=physical_keys.function_row(
                               self.hardware_keys, self.captured, symbols=self.original_symbols)
                           if functions is None else functions,
                           keypad=physical_keys.inventory_has_numeric_keypad(inventory) if keypad is None else keypad,
                           geometry=geometry)
        for mod in self.mods:
            mod.connect("toggled", self.refresh)
        for lock in (self.caps_preview, self.num_preview):
            lock.connect("toggled", lambda _: self.refresh_keys(b.split_rules(self.data)[1]))
        scroll.add(frame)
        self.notebook.append_page(page, Gtk.Label(label="Teclado físico"))
        tools = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        tools.pack_start(row(button("Importar…", lambda: self.file(False)),
                             button("Exportar…", lambda: self.file(True)),
                             button("Simular secuencia…", lambda: self.capture(False, test=True)),
                             button("Restablecer todo", self.reset)), False, False, 0)
        self.notebook.append_page(tools, Gtk.Label(label="Opciones"))
        self.status = Gtk.Label(xalign=0, ellipsize=3)
        self.pack_start(self.status, False, False, 0)
        self.refresh()

    def redraw_geometry(self):
        self.set_positions(self.positions, refresh=False, functions=self.functions, keypad=self.keypad,
                           original_symbols=self.original_symbols, geometry=self.geometry)
        self.refresh_keys(b.split_rules(self.data)[1])

    def set_positions(self, positions, refresh=True, *, functions=None, keypad=None,
                      original_symbols=None, geometry=None, captured=None):
        self.positions = frozenset(positions)
        self.geometry = geometry or physical_keys.row_geometry("auto", self.positions)
        if functions is not None:
            self.functions = tuple(functions)
        if keypad is not None:
            self.keypad = keypad
        if original_symbols is not None:
            self.original_symbols = original_symbols
        if captured is not None:
            self.captured = set(captured)
        self.function_codes = {item[0] for item in self.functions}
        for child in self.key_grid.get_children():
            child.destroy()
        self.keys.clear()
        self.key_names = {}
        def key_button(name, fallback):
            alias = physical_keys.shortcut_label(name)
            if alias in b.SPECIAL or (physical_keys.is_alphanumeric(name)
                                      and name in physical_keys.supported_positions()):
                key = button(alias, lambda k=alias: self.choose(self.physical(k)))
                self.keys[alias] = key
                self.key_names[alias] = name
                return key
            if name in self.function_codes:
                key = Gtk.Button(label=physical_keys.function_key_legend(name, self.original_symbols.get(name, ())))
                key.set_tooltip_text(self.function_tooltip(name) + "\nPosición no configurable como atajo")
                key.set_sensitive(False)
                return key
            # Modifier keys occupy their real positions but are layer selectors,
            # not standalone shortcut triggers.
            mod = {"LCTL": "Ctrl", "RCTL": "Ctrl", "LWIN": "Super", "RWIN": "Super",
                   "LALT": "Alt", "RALT": "AltGr", "LFSH": "Shift", "RTSH": "Shift"}.get(name)
            if mod:
                toggle = next(w for w in self.mods if w.get_label() == mod)
                key = button(fallback, lambda: toggle.set_active(not toggle.get_active()))
                key.set_tooltip_text("Activar o desactivar " + mod)
            else:
                key = Gtk.Button(label=fallback)
                key.set_sensitive(False)
                key.set_tooltip_text("Posición no configurable como atajo")
            return key
        keyboard_view.populate(self.key_grid, physical_keys.layout_rows(self.positions, self.geometry),
                               self.functions, self.keypad, self.zoom, key_button)
        self.key_grid.show_all()
        if refresh:
            self.refresh()

    def selected_modifiers(self):
        return [w.get_label().lower() for w in self.mods if w.get_active()]

    def reset_selected_layer(self):
        mods = self.selected_modifiers()
        keys = b.layer_rules(self.data, mods)
        if not keys:
            return message(self.window, "No hay asignaciones manuales en esta capa.")
        name = "+".join(m.title() for m in mods)
        if message(self.window, f"¿Quitar {len(keys)} asignaciones que empiezan en {name}? "
                   "Se recuperará la referencia o el comportamiento original.", True):
            self.data = b.reset_layer(self.data, mods)
            self.refresh()

    @property
    def dirty(self):
        return self.data != self.original

    def save(self):
        try:
            configured = b.save(self.profile, self.data, profile_store.PROFILES)
            current = next(p for p in profile_store.load_profiles() if p["id"] == self.profile["id"])
            self.profile = current
            self.data = b.load(current)
            self.original = b.decode(self.data)
            self.refresh()
            self.status.set_text("Guardado. Activa la distribución para usar los cambios." if configured else "Atajos guardados.")
        except (ValueError, KeyError, OSError, StopIteration, user_xkb.PublicationError) as exc:
            message(self.window, str(exc) or "No se pudo volver a leer el perfil.")

    def listbox(self, box):
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        box.pack_start(scroll, True, True, 0)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        scroll.add(content)
        return content

    def physical(self, letter):
        return b.chord("+".join(self.selected_modifiers() + [letter]), first=False)

    def filter_references(self, *_):
        import unicodedata
        def normalized(value):
            return "".join(ch for ch in unicodedata.normalize("NFD", value.casefold())
                           if not unicodedata.combining(ch))
        catalog = b.model.references.catalogue()
        active = self.data["reference"]
        self.ref_label.set_text("Actual · " + catalog[active][0])
        self.ref_label.set_max_width_chars(32)
        self.ref_label.set_tooltip_text(catalog[active][0])
        query = normalized(self.ref_search.get_text()).split()
        self.ref_items.clear()
        for key in [active] + [k for k in catalog if k != active]:
            label = catalog[key][0]
            text = normalized(label + " " + key)
            if all(word in text for word in query):
                self.ref_items.append(("✓" if key == active else "", label, key))
        if not len(self.ref_items):
            self.ref_items.append(("", "No se encontraron distribuciones", ""))

    def select_reference(self, view, path, column):
        selected = self.ref_items[path][2]
        if not selected or selected == self.data["reference"]:
            return
        if selected != "original":
            try:
                b.model.references.letters(selected, False)
            except (OSError, ValueError):
                return message(self.window, "No se pudo cargar esta variante en el equipo.")
        self.data["reference"] = selected
        self.refresh()

    def choose(self, key):
        self.edit_rule(key)

    def edit_rule(self, key="", action=""):
        self.editing = key if key in self.data["rules"] else None
        dialog = Gtk.Dialog(title="Editar atajo" if self.editing else "Añadir atajo",
                            transient_for=self.window, modal=True)
        self.form = dialog
        dialog.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        dialog.add_button("Aplicar", Gtk.ResponseType.OK)
        area = dialog.get_content_area()
        area.set_border_width(16)
        area.set_spacing(10)
        self.source = Gtk.Entry(placeholder_text="Ej. Ctrl+H")
        self.source.set_text(key)
        self.target = Gtk.Entry(placeholder_text="Ej. Ctrl+Z")
        current = self.data["rules"].get(key, "")
        choices = [""] + list(b.CATALOG)
        picker = combo(["Enviar combinación o macro"] + [
            label + ("  ·  " + target if target else "  ·  Solo simulación local")
            for _, label, target in b.CATALOG.values()])
        self.target.set_text("" if current == "disabled" else current)
        area.add(Gtk.Label(label="Al pulsar", xalign=0))
        area.add(row(self.source, button("Capturar", lambda: self.capture(False)),
                     button("Añadir paso", lambda: self.capture(True))))
        area.add(Gtk.Label(label="Realizar", xalign=0))
        area.add(picker)
        custom = row(self.target, button("Capturar", lambda: self.capture(False, True)),
                     button("Añadir paso", lambda: self.capture(True, True)))
        area.add(custom)
        block = Gtk.CheckButton(label="Bloquear esta combinación (solo prueba local)")
        block.set_active(current == "disabled")
        block.set_tooltip_text("En la prueba no produce ninguna acción. Fuera del editor sigue funcionando la referencia.")
        area.add(block)
        hint = Gtk.Label(xalign=0, wrap=True, max_width_chars=58)
        area.add(hint)
        def preview(*_):
            selected = "disabled" if block.get_active() else choices[picker.get_active()]
            picker.set_sensitive(not block.get_active())
            custom.set_visible(not selected)
            try:
                src = b.trigger(self.source.get_text())
                dst = b.steps(selected or self.target.get_text())
                trial = b.decode(self.data)
                if self.editing:
                    trial["rules"].pop(self.editing, None)
                b.assign(trial, src, dst, True)
                _, drafts = b.project(trial)
                hint.set_text("Solo funciona en la prueba del editor. La referencia seguirá activa fuera de UOK." if src in drafts
                              else src + " → " + b.describe(dst))
            except ValueError as exc:
                hint.set_text(str(exc) if self.source.get_text() and (selected or self.target.get_text())
                              else "Captura la combinación y elige qué debe hacer.")
        block.connect("toggled", preview)
        picker.connect("changed", preview)
        self.source.connect("changed", preview)
        self.target.connect("changed", preview)
        dialog.show_all()
        picker.set_active(choices.index(action or b.ALIASES.get(current, current if current in choices else "")))
        preview()
        try:
            while dialog.run() == Gtk.ResponseType.OK:
                dst = "disabled" if block.get_active() else choices[picker.get_active()] or self.target.get_text()
                if self.apply(self.source.get_text(), dst):
                    break
        finally:
            self.form = None
            dialog.destroy()

    def item(self, label, detail, callback, edit=False):
        line = Gtk.Box(spacing=8, margin=3)
        line.pack_start(Gtk.Label(label=label, xalign=0, ellipsize=3), True, True, 0)
        info = Gtk.Label(label=detail, xalign=1, ellipsize=3)
        info.set_tooltip_text(detail)
        if detail.startswith("Sin asignar"):
            info.get_style_context().add_class("dim-label")
        line.pack_start(info, True, True, 0)
        line.pack_start(button("Editar…" if edit else "Asignar…", callback), False, False, 0)
        return line

    def refresh(self, *_):
        if not _ or _[0] is not self.search:
            self.filter_references()
        for widget in (self.actions, self.rules):
            for child in widget.get_children():
                child.destroy()
        live, drafts = b.split_rules(self.data)
        try:
            b.manual_shortcuts.plan(live)
            note = "Cambios sin guardar" if self.dirty else "Sin cambios pendientes"
            if drafts:
                note += f" · {len(drafts)} solo en la prueba del editor"
            self.save_btn.set_sensitive(self.dirty)
        except ValueError as exc:
            note = "No se puede guardar. " + str(exc)
            self.save_btn.set_sensitive(False)
        note = self.name + " · " + note
        self.status.set_text(note)
        self.status.set_tooltip_text(note)
        if self.on_change:
            self.on_change()
        self.refresh_keys(drafts)
        for name, (category, label, combo_key) in b.CATALOG.items():
            if self.category.get_active_text() not in ("Todas", category):
                continue
            shortcuts = " · ".join((key + " (prueba local)" if key in drafts else key)
                                   for key in b.sources(self.data, name)).replace("(auto)", "(automático)")
            detail = shortcuts or "Sin asignar"
            if not combo_key:
                detail += " · Solo simulación local"
            if self.search.get_text().casefold() in (category + " " + label + " " + detail).casefold():
                line = self.item(label, detail, lambda n=name: self.edit_rule(action=n))
                manual = [k for k, v in self.data["rules"].items() if v == (combo_key or name)]
                if manual:
                    line.pack_start(button("Desvincular…", lambda n=name, keys=manual:
                                           self.unlink_action(n, keys)), False, False, 0)
                self.actions.add(line)
        if not self.actions.get_children():
            self.actions.add(Gtk.Label(label="No hay acciones que coincidan."))
        for src, dst in self.data["rules"].items():
            detail = b.describe(dst)
            if src in drafts:
                detail += " · Solo en la prueba del editor"
            elif self.original["rules"].get(src) != dst:
                detail += " · Sin guardar"
            line = self.item(src, detail, lambda k=src: self.choose(k), True)
            line.pack_start(button("Quitar", lambda k=src: self.remove_rule(k)), False, False, 0)
            self.rules.add(line)
        if not self.data["rules"]:
            self.rules.add(Gtk.Label(label="Sin atajos personalizados. Añade uno o elige una acción.", margin=10))
        self.rules.show_all()
        self.actions.show_all()

    def function_tooltip(self, name):
        return physical_keys.function_key_tooltip(
            name, self.original_symbols.get(name, ()), advertised=self.hardware_keys,
            captured=name in self.captured)

    def refresh_keys(self, drafts):
        mods = self.selected_modifiers()
        previews = layout_preview.shortcut_previews(
            self.data, self.original_keymap, self.key_names, self.original_symbols, mods,
            caps_lock=self.caps_preview.get_active(), num_lock=self.num_preview.get_active(), drafts=drafts)
        for letter, key in self.keys.items():
            preview = previews[letter]
            src, val = preview["source"], preview["binding"]
            key.set_sensitive("+" in src)
            name = self.key_names[letter]
            symbols = self.original_symbols.get(name, ())
            original, output = preview["original"], preview["output"]
            suffix = "*" if src in self.data["rules"] else ""
            if src in drafts:
                suffix += "†"
            if name in self.function_codes:
                legend = physical_keys.function_key_legend(name, symbols, output=output)
                if suffix and "\n" not in legend:
                    legend += "\n" + physical_keys.shortcut_display(name)
                key.set_label(legend + suffix)
                tooltip = self.function_tooltip(name) + "\n"
            else:
                key.set_label(physical_keys.shortcut_display(name) + "\n" +
                              layout_preview.compact_symbol(output) + suffix)
                tooltip = ""
            tooltip += ("Salida XKB original: " + (original or "Sin símbolo")
                        if preview["original_verified"] else
                        "Nivel nominal original (no verificado): " + (original or "no disponible"))
            if preview["kind"] != "original":
                kind = {"reference": "Referencia XKB simulada", "fallback": "Posición ausente en la referencia; se conserva el original", "remap": "Remapeo previsto",
                        "draft": "Simulación local", "unverified": "Salida no verificada"}[preview["kind"]]
                tooltip += "\n" + kind + ": " + (output or "no disponible")
            if name in self.function_codes:
                tooltip += "\nRemapeo de atajos de función: solo simulación local"
            key.set_tooltip_text(src + " → " + b.describe(val or "Original")
                                 + "\n" + tooltip
                                 + ("\n* personalizada" if suffix else "")
                                 + ("\nSolo simulación local" if src in drafts else ""))

    def unlink_action(self, name, keys):
        label = b.CATALOG[name][1]
        if message(self.window, f"¿Quitar los atajos personalizados de {label}?\n"
                   + " · ".join(keys) + "\nSe recuperarán los atajos automáticos.",
                   True, "Desvincular"):
            for key in keys:
                del self.data["rules"][key]
            self.refresh()

    def remove_rule(self, key):
        del self.data["rules"][key]
        self.refresh()

    def apply(self, src, dst):
        temp = b.decode(self.data)
        try:
            src, dst = b.trigger(src), b.steps(dst)
            if self.editing and self.editing != src:
                temp["rules"].pop(self.editing, None)
            try:
                b.assign(temp, src, dst)
            except b.Conflict:
                previous = b.describe(temp["rules"][src])
                if not message(self.form, f"¿Reasignar {src}?\n\nActual: {previous}\nNueva: {b.describe(dst)}", True, "Reasignar"):
                    return False
                b.assign(temp, src, dst, True)
        except ValueError as exc:
            message(self.form, exc)
            return False
        self.data = temp
        self.refresh()
        self.notebook.set_current_page(1)
        return True

    def reset_category(self):
        category = self.category.get_active_text()
        if category == "Todas":
            return message(self.window, "Elige primero una categoría.")
        keys = [k for k, v in self.data["rules"].items()
                if b.CATALOG.get(b.ALIASES.get(v, v), (None,))[0] == category]
        if keys and message(self.window, f"¿Quitar {len(keys)} asignaciones manuales de {category}?", True):
            for key in keys:
                del self.data["rules"][key]
            self.refresh()

    def reset(self):
        if message(self.window, "¿Quitar todas las asignaciones y la referencia?", True):
            self.data["rules"].clear()
            self.data["reference"] = "original"
            self.refresh()

    def capture(self, append, output=False, test=False):
        dialog = Gtk.Dialog(title="Pulsa una combinación · Esc para cancelar", transient_for=getattr(self, "form", None) or self.window, modal=True)
        dialog.set_default_size(440, 100)
        dialog.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        preview = b.Preview(self.data)
        keycodes = physical_keys.session_keycodes() if not output else {}
        if test:
            result = Gtk.Label(label="Simulación local · 1,5 s entre pasos · Esc para salir", margin=16)
            dialog.get_content_area().add(result)
        def pressed(_, event):
            if event.keyval == Gdk.KEY_Escape and not (event.state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK | Gdk.ModifierType.SUPER_MASK | Gdk.ModifierType.MOD4_MASK | Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.MOD5_MASK)):
                dialog.response(Gtk.ResponseType.CANCEL)
                return True
            if event.is_modifier:
                return True
            key = Gdk.keyval_name(event.keyval) or ""
            if not output:
                try:
                    key = physical_keys.captured_label(event.hardware_keycode, keycodes)
                except ValueError as exc:
                    dialog.set_title(str(exc))
                    return True
            mask = Gdk.ModifierType
            mods = [name for name, bit in (("Ctrl",mask.CONTROL_MASK), ("Alt",mask.MOD1_MASK),
                    ("Super",mask.SUPER_MASK | mask.MOD4_MASK), ("Shift",mask.SHIFT_MASK),
                    ("Altgr",mask.MOD5_MASK)) if event.state & bit]

            try:
                if test:
                    result.set_text(preview.feed("+".join(mods + [key]), time.monotonic()))
                    return True
                field = self.target if output else self.source
                prefix = field.get_text().strip() if append else ""
                value = b.chord("+".join(mods + [key]), not output, not prefix and not output)
            except ValueError as exc:
                dialog.set_title(str(exc))
                return True
            field.set_text((prefix + ", " if prefix else "") + value)
            dialog.response(Gtk.ResponseType.OK)
            return True
        dialog.connect("key-press-event", pressed)
        dialog.show_all()
        dialog.run()
        dialog.destroy()

    def file(self, export):
        dlg = Gtk.FileChooserDialog(title="Atajos JSON", transient_for=self.window,
            action=Gtk.FileChooserAction.SAVE if export else Gtk.FileChooserAction.OPEN)
        dlg.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        dlg.add_button("Exportar" if export else "Importar", Gtk.ResponseType.OK)
        if export:
            dlg.set_current_name("atajos.json")
            dlg.set_do_overwrite_confirmation(True)
        try:
            if dlg.run() == Gtk.ResponseType.OK:
                path = Path(dlg.get_filename())
                if export:
                    path.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
                else:
                    temp = b.parse_json(path.read_text(encoding="utf-8"))
                    b.project(temp)
                    self.data = temp
                    self.ref_search.set_text("")
                    self.refresh()
        except (ValueError, OSError) as exc:
            message(self.window, exc)
        finally:
            dlg.destroy()


def open_editor(parent, selected=None):
    profiles = []
    for profile in profile_store.load_profiles():
        try:
            b.service.ordinary(profile)
        except (ValueError, user_xkb.PublicationError):
            continue
        profiles.append(profile)
    if not profiles:
        return message(parent, "Guarda primero una configuración de UOK.")
    if parent is not None or not selected:
        dlg = Gtk.Dialog(title="Editar atajos de un perfil", transient_for=parent, modal=True)
        picker = combo([p["name"] + " · " + p["id"] for p in profiles])
        picker.set_active(next((i for i,p in enumerate(profiles) if p["id"] == selected), 0))
        dlg.get_content_area().add(picker)
        dlg.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        dlg.add_button("Editar", Gtk.ResponseType.OK)
        dlg.show_all()
        result = dlg.run()
        selected = profiles[picker.get_active()]["id"]
        dlg.destroy()
        if result != Gtk.ResponseType.OK:
            return
    profile = next((p for p in profiles if p["id"] == selected), None)
    if not profile:
        return message(parent, "Selecciona un perfil normal de UOK.")
    dialog = Gtk.Dialog(title="Atajos · " + profile["name"], transient_for=parent, modal=True)
    dialog.set_default_size(800, 510)
    dialog.add_button("Cerrar", Gtk.ResponseType.CLOSE)
    try:
        panel = ShortcutPanel(dialog, profile)
        dialog.get_content_area().pack_start(panel, True, True, 0)
        dialog.show_all()
        while True:
            dialog.run()
            if not panel.dirty or message(dialog, "¿Descartar los cambios sin guardar?", True, "Descartar"):
                break
    except ValueError as exc:
        message(parent, exc)
    finally:
        dialog.destroy()
