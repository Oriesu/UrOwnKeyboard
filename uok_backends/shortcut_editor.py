"""Profile shortcut editor shared by the GTK application and CLI."""
import json
import time
from pathlib import Path
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk
from . import bindings as b, profile_store, user_xkb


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


def message(parent, text, ask=False):
    dialog = Gtk.MessageDialog(transient_for=parent, modal=True, text=str(text),
        message_type=Gtk.MessageType.QUESTION if ask else Gtk.MessageType.INFO,
        buttons=Gtk.ButtonsType.YES_NO if ask else Gtk.ButtonsType.OK)
    try:
        return dialog.run() == Gtk.ResponseType.YES
    finally:
        dialog.destroy()


class Editor(Gtk.Dialog):
    def __init__(self, parent, profile):
        super().__init__(title="Atajos · " + profile["name"], transient_for=parent, modal=True)
        self.set_default_size(850, 620)
        self.profile = profile
        self.data = b.load(profile)
        self.original = b.decode(self.data)
        self.editing = None
        self.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        self.add_button("Guardar perfil", Gtk.ResponseType.OK)
        box = self.get_content_area()
        box.set_border_width(14)
        box.set_spacing(10)
        self.reference_picker = combo(b.model.REFERENCES)
        self.reference_picker.set_active(b.model.REFERENCES.index(self.data["reference"]))
        self.reference_picker.connect("changed", self.reference)
        box.add(row(Gtk.Label(label="Referencia"), self.reference_picker,
                    button("Importar…", lambda: self.file(False)),
                    button("Exportar…", lambda: self.file(True)),
                    button("Restablecer todo", self.reset)))
        self.notebook = Gtk.Notebook()
        box.pack_start(self.notebook, True, True, 0)
        keyboard = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin=12)
        self.mods = [Gtk.ToggleButton(label=name) for name in ("Ctrl", "Alt", "Super", "Shift")]
        self.mods[0].set_active(True)
        keyboard.add(row(*self.mods))
        self.keys = {}
        for letters in ("QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"):
            line = Gtk.Box(spacing=4, homogeneous=True)
            for letter in letters:
                key = button(letter, lambda k=letter: self.choose(self.physical(k)))
                self.keys[letter] = key
                line.add(key)
            keyboard.add(line)
        for mod in self.mods:
            mod.connect("toggled", self.refresh)
        keyboard.add(Gtk.Label(label="Posición física QWERTY arriba · salida prevista debajo · * personalizada"))
        self.notebook.append_page(keyboard, Gtk.Label(label="Teclado"))
        actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        self.search = Gtk.SearchEntry(placeholder_text="Buscar una acción o combinación")
        self.category = combo(["Todas"] + list(dict.fromkeys(x[0] for x in b.CATALOG.values())))
        actions.add(row(self.search, self.category, button("Restablecer categoría", self.reset_category)))
        self.search.connect("search-changed", self.refresh)
        self.category.connect("changed", self.refresh)
        self.actions = self.listbox(actions)
        self.notebook.append_page(actions, Gtk.Label(label="Acciones"))
        rules = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        self.rules = self.listbox(rules)
        self.notebook.append_page(rules, Gtk.Label(label="Asignaciones y secuencias"))
        self.source = Gtk.Entry(placeholder_text="Ctrl+H o Ctrl+K, Ctrl+C")
        self.target = Gtk.Entry(placeholder_text="Ctrl+Z o select-all, wait:100, copy")
        self.source.connect("changed", self.preview)
        box.add(row(Gtk.Label(label="Entrada"), self.source,
                    button("Capturar", lambda: self.capture(False)),
                    button("Añadir paso", lambda: self.capture(True))))
        box.add(row(Gtk.Label(label="Salida"), self.target,
                    button("Añadir paso", lambda: self.capture(True, output=True)),
                    button("Aplicar al borrador", self.apply)))
        box.add(row(button("Probar secuencia…", lambda: self.capture(False, test=True)),
                    button("Nuevo", self.clear_fields),
                    button("Desactivar (borrador)", lambda: self.target.set_text("disabled"))))
        self.status = Gtk.Label(xalign=0, wrap=True)
        box.add(self.status)
        box.add(Gtk.Label(label="Las secuencias, macros y acciones sin soporte se guardan como borradores.\n"
                          "La referencia sigue activa en esas teclas. Pulsa Guardar perfil para publicar los remapeos.",
                          xalign=0))
        self.refresh()

    def listbox(self, box):
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        box.pack_start(scroll, True, True, 0)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        scroll.add(content)
        return content

    def physical(self, letter):
        return "+".join([w.get_label() for w in self.mods if w.get_active()] + [letter])

    def preview(self, *_):
        try:
            self.status.set_text("Resultado actual · " + b.describe(b.resolve(self.data, self.source.get_text())))
        except ValueError:
            self.status.set_text("Selecciona una combinación o una acción.")

    def reference(self, *_):
        self.data["reference"] = self.reference_picker.get_active_text()
        self.refresh()

    def choose(self, key):
        self.editing = key if key in self.data["rules"] else None
        self.source.set_text(key)
        self.target.set_text(self.data["rules"].get(key, ""))
        self.target.grab_focus()

    def action(self, name):
        self.target.set_text(name)
        self.source.grab_focus()

    def refresh(self, *_):
        for widget in (self.actions, self.rules):
            for child in widget.get_children():
                child.destroy()
        for letter, key in self.keys.items():
            src = self.physical(letter)
            key.set_sensitive("+" in src)
            val = self.data["rules"].get(src) or b.automatic(self.data, src)
            label = (val.split("+")[-1] if val and "+" in val and "," not in val else "…" if val else "·")
            key.set_label(letter + "\n" + label + ("*" if src in self.data["rules"] else ""))
            key.set_tooltip_text(src + " → " + b.describe(val or "Original"))
        for name, (category, label, combo_key) in b.CATALOG.items():
            if self.category.get_active_text() not in ("Todas", category):
                continue
            text = category + "   /   " + label + "     " + " · ".join(b.sources(self.data, name))
            if not combo_key:
                text += "   (borrador)"
            if self.search.get_text().casefold() in text.casefold():
                self.actions.add(button(text, lambda n=name: self.action(n)))
        try:
            _, drafts = b.project(self.data)
        except ValueError as exc:
            self.status.set_text(str(exc))
            drafts = self.data["rules"]
        for src, dst in self.data["rules"].items():
            text = src + " → " + b.describe(dst) + ("   (borrador)" if src in drafts else "")
            self.rules.add(row(button(text, lambda k=src: self.choose(k)),
                               button("Quitar", lambda k=src: self.remove(k))))
        self.rules.show_all()
        self.actions.show_all()

    def clear_fields(self):
        self.editing = None
        self.source.set_text("")
        self.target.set_text("")

    def remove(self, key):
        del self.data["rules"][key]
        self.clear_fields()
        self.refresh()

    def apply(self):
        temp = b.decode(self.data)
        src, dst = self.source.get_text(), self.target.get_text()
        if self.editing and self.editing != src:
            if not message(self, f"¿Mover la asignación de {self.editing} a {src}?", True):
                return False
            temp["rules"].pop(self.editing, None)
        try:
            try:
                b.assign(temp, src, dst)
            except b.Conflict as exc:
                if not message(self, str(exc) + ". ¿Reasignar?", True):
                    return False
                b.assign(temp, src, dst, True)
            # Validate the combined group budget on save, allowing paired edits.
        except ValueError as exc:
            message(self, exc)
            return False
        self.data = temp
        self.clear_fields()
        self.refresh()
        self.notebook.set_current_page(2)
        return True

    def reset_category(self):
        category = self.category.get_active_text()
        if category == "Todas":
            return message(self, "Elige primero una categoría.")
        keys = [k for k, v in self.data["rules"].items()
                if b.CATALOG.get(b.ALIASES.get(v, v), (None,))[0] == category]
        if keys and message(self, f"¿Quitar {len(keys)} asignaciones manuales de {category}?", True):
            for key in keys:
                del self.data["rules"][key]
            self.clear_fields()
            self.refresh()

    def reset(self):
        if message(self, "¿Quitar todas las asignaciones y la referencia?", True):
            self.data["rules"].clear()
            self.reference_picker.set_active(0)
            self.clear_fields()
            self.refresh()

    def capture(self, append, output=False, test=False):
        dialog = Gtk.Dialog(title="Pulsa una combinación · Esc para cancelar", transient_for=self, modal=True)
        dialog.set_default_size(440, 100)
        dialog.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        preview = b.Preview(self.data)
        if test:
            result = Gtk.Label(label="Simulación local · 1,5 s entre pasos · Esc para salir", margin=16)
            dialog.get_content_area().add(result)
        def pressed(_, event):
            if event.keyval == Gdk.KEY_Escape:
                dialog.response(Gtk.ResponseType.CANCEL)
                return True
            if event.is_modifier:
                return True
            key = Gdk.keyval_name(event.keyval) or ""
            if not output:
                for start, chars in ((10,"1234567890"), (24,"QWERTYUIOP"), (38,"ASDFGHJKL"), (52,"ZXCVBNM")):
                    if start <= event.hardware_keycode < start + len(chars):
                        key = chars[event.hardware_keycode-start]
                        break
            mask = Gdk.ModifierType
            mods = [name for name, bit in (("Ctrl",mask.CONTROL_MASK), ("Alt",mask.MOD1_MASK),
                    ("Super",mask.SUPER_MASK | mask.MOD4_MASK), ("Shift",mask.SHIFT_MASK),
                    ("Altgr",mask.MOD5_MASK)) if event.state & bit]
            field = self.target if output else self.source
            prefix = field.get_text().strip() if append else ""
            try:
                if test:
                    result.set_text(preview.feed("+".join(mods + [key]), time.monotonic()))
                    return True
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
        dlg = Gtk.FileChooserDialog(title="Atajos JSON", transient_for=self,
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
                    self.reference_picker.set_active(b.model.REFERENCES.index(temp["reference"]))
                    self.clear_fields()
                    self.refresh()
        except (ValueError, OSError) as exc:
            message(self, exc)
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
    try:
        dialog = Editor(parent, profile)
    except ValueError as exc:
        return message(parent, exc)
    try:
        dialog.show_all()
        while dialog.run() == Gtk.ResponseType.OK:
            if dialog.source.get_text() or dialog.target.get_text():
                if not dialog.apply():
                    continue
            try:
                if dialog.original != dialog.data:
                    configured = b.save(profile, dialog.data, profile_store.PROFILES)
                    if configured:
                        message(dialog, "Perfil actualizado. Actívalo para usar los cambios.")
                break
            except (ValueError, OSError, user_xkb.PublicationError) as exc:
                message(dialog, exc)
    finally:
        dialog.destroy()
