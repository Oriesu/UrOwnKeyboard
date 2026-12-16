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
    def __init__(self, parent, profile=None, name="", create=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        self.window = parent
        self.profile = profile
        self.data = b.load(profile) if profile else b.decode(
            {"version": 2, "reference": "original", "rules": {}})
        self.original = b.decode(self.data)
        self.editing = None
        self.title = Gtk.Label(xalign=0, ellipsize=3)
        self.title.set_text("Atajos · " + (profile["name"] if profile else name + " (copia nueva)"))
        self.title.get_style_context().add_class("heading")
        self.reference_picker = combo(["Original", "QWERTY", "QWERTZ", "AZERTY"])
        self.reference_picker.set_active(b.model.REFERENCES.index(self.data["reference"]))
        self.reference_picker.connect("changed", self.reference)
        self.save_btn = button("Guardar atajos" if profile else "Crear copia UOK…",
                               self.save if profile else create)
        self.save_btn.get_style_context().add_class("suggested-action")
        top = row(self.title, Gtk.Label(label="Referencia"), self.reference_picker,
                  button("Añadir atajo…", self.edit_rule), self.save_btn)
        top.set_child_packing(self.title, True, True, 0, Gtk.PackType.START)
        self.pack_start(top, False, False, 0)
        self.notebook = Gtk.Notebook()
        self.pack_start(self.notebook, True, True, 0)
        rules = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin=4)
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
        scroll.add(keyboard)
        self.notebook.append_page(scroll, Gtk.Label(label="Teclado físico"))
        tools = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin=8)
        tools.pack_start(row(button("Importar…", lambda: self.file(False)),
                             button("Exportar…", lambda: self.file(True)),
                             button("Simular secuencia…", lambda: self.capture(False, test=True)),
                             button("Restablecer todo", self.reset)), False, False, 0)
        self.notebook.append_page(tools, Gtk.Label(label="Opciones"))
        self.status = Gtk.Label(xalign=0, ellipsize=3)
        self.pack_start(self.status, False, False, 0)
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
        return "+".join([w.get_label() for w in self.mods if w.get_active()] + [letter])

    def reference(self, *_):
        self.data["reference"] = b.model.REFERENCES[self.reference_picker.get_active()]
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
        choices = [""] + list(b.CATALOG) + ["disabled"]
        picker = combo(["Enviar combinación o macro"] + [
            label + ("  ·  " + target if target else "  ·  Solo simulación")
            for _, label, target in b.CATALOG.values()] + ["Desactivar · Solo simulación"])
        self.target.set_text(current)
        area.add(Gtk.Label(label="Al pulsar", xalign=0))
        area.add(row(self.source, button("Capturar", lambda: self.capture(False)),
                     button("Añadir paso", lambda: self.capture(True))))
        area.add(Gtk.Label(label="Realizar", xalign=0))
        area.add(picker)
        custom = row(self.target, button("Capturar", lambda: self.capture(False, True)),
                     button("Añadir paso", lambda: self.capture(True, True)))
        area.add(custom)
        hint = Gtk.Label(xalign=0, wrap=True, max_width_chars=58)
        area.add(hint)
        def preview(*_):
            selected = choices[picker.get_active()]
            custom.set_visible(not selected)
            try:
                src = b.trigger(self.source.get_text())
                dst = b.steps(selected or self.target.get_text())
                trial = b.decode(self.data)
                if self.editing:
                    trial["rules"].pop(self.editing, None)
                b.assign(trial, src, dst, True)
                _, drafts = b.project(trial)
                hint.set_text("Solo simulación. La referencia seguirá activa." if src in drafts
                              else src + " → " + b.describe(dst))
            except ValueError as exc:
                hint.set_text(str(exc) if self.source.get_text() and (selected or self.target.get_text())
                              else "Captura la combinación y elige qué debe hacer.")
        picker.connect("changed", preview)
        self.source.connect("changed", preview)
        self.target.connect("changed", preview)
        dialog.show_all()
        picker.set_active(choices.index(action or b.ALIASES.get(current, current if current in choices else "")))
        preview()
        try:
            while dialog.run() == Gtk.ResponseType.OK:
                dst = choices[picker.get_active()] or self.target.get_text()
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
        line.pack_start(info, True, True, 0)
        line.pack_start(button("Editar…" if edit else "Asignar…", callback), False, False, 0)
        return line

    def refresh(self, *_):
        for widget in (self.actions, self.rules):
            for child in widget.get_children():
                child.destroy()
        try:
            _, drafts = b.project(self.data)
            note = "Cambios sin guardar" if self.dirty else "Sin cambios pendientes"
            if drafts:
                note += f" · {len(drafts)} solo en simulación"
            self.save_btn.set_sensitive(self.dirty)
        except ValueError as exc:
            drafts = self.data["rules"]
            note = str(exc)
            self.save_btn.set_sensitive(False)
        self.status.set_text(note)
        self.status.set_tooltip_text(note)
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
            shortcuts = " · ".join(b.sources(self.data, name)).replace("(auto)", "(automático)")
            detail = shortcuts or ("Sin asignar" if combo_key else "Solo simulación")
            if self.search.get_text().casefold() in (category + " " + label + " " + detail).casefold():
                self.actions.add(self.item(label, detail, lambda n=name: self.edit_rule(action=n)))
        if not self.actions.get_children():
            self.actions.add(Gtk.Label(label="No hay acciones que coincidan."))
        for src, dst in self.data["rules"].items():
            detail = b.describe(dst) + (" · Solo simulación" if src in drafts else "")
            line = self.item(src, detail, lambda k=src: self.choose(k), True)
            line.pack_start(button("Quitar", lambda k=src: self.remove_rule(k)), False, False, 0)
            self.rules.add(line)
        if not self.data["rules"]:
            self.rules.add(Gtk.Label(label="Sin atajos personalizados. Añade uno o elige una acción.", margin=10))
        self.rules.show_all()
        self.actions.show_all()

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
        self.notebook.set_current_page(0)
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
            self.reference_picker.set_active(0)
            self.refresh()

    def capture(self, append, output=False, test=False):
        dialog = Gtk.Dialog(title="Pulsa una combinación · Esc para cancelar", transient_for=getattr(self, "form", None) or self.window, modal=True)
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
                    self.reference_picker.set_active(b.model.REFERENCES.index(temp["reference"]))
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
