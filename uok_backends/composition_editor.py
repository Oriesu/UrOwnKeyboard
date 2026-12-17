"""Local editor for composition dictionaries; preview never sends input to other apps."""
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk
from . import composition as c


def show(parent):
    dialog = Gtk.Dialog(title="Métodos personalizados", transient_for=parent, modal=True)
    dialog.set_default_size(850, 620)
    dialog.add_button("Cerrar", Gtk.ResponseType.CLOSE)
    box = dialog.get_content_area()
    box.set_border_width(12)
    box.set_spacing(8)
    toolbar = Gtk.Box(spacing=6)
    selector = Gtk.ComboBoxText()
    toolbar.pack_start(selector, True, True, 0)
    buttons = {}
    for label in ("Nuevo", "Importar…", "Exportar…", "Eliminar", "Guardar"):
        button = Gtk.Button(label=label)
        toolbar.pack_start(button, False, False, 0)
        buttons[label] = button
    box.pack_start(toolbar, False, False, 0)
    fields = Gtk.Box(spacing=6)
    ident = Gtk.Entry(placeholder_text="mi_metodo")
    name = Gtk.Entry(placeholder_text="Mi método")
    for title, field in (("ID", ident), ("Nombre", name)):
        fields.pack_start(Gtk.Label(label=title), False, False, 0)
        fields.pack_start(field, True, True, 0)
    box.pack_start(fields, False, False, 0)
    box.pack_start(Gtk.Label(label="Reglas: secuencia, resultado y prioridad separados por tabuladores. "
                             "Una regla por línea; se admiten varios candidatos por secuencia.",
                             xalign=0, wrap=True), False, False, 0)
    editor = Gtk.TextView(monospace=True)
    buffer = editor.get_buffer()
    scroll = Gtk.ScrolledWindow()
    scroll.add(editor)
    box.pack_start(scroll, True, True, 0)
    preview = Gtk.Entry(placeholder_text="Secuencia para previsualizar, por ejemplo ni")
    box.pack_start(preview, False, False, 0)
    result = Gtk.Label(xalign=0, wrap=True, selectable=True)
    box.pack_start(result, False, False, 0)
    status = Gtk.Label(xalign=0, wrap=True)
    box.pack_start(status, False, False, 0)
    box.pack_start(Gtk.Label(label="Guarda el diccionario y vuelve al catálogo para publicarlo mediante m17n. La previsualización es local.",
                             xalign=0, wrap=True), False, False, 0)
    previous = None
    changing = False
    dirty = False

    def error(exc):
        status.set_text(str(exc))

    def snapshot():
        raw = buffer.get_text(buffer.get_start_iter(), buffer.get_end_iter(), True)
        rules = []
        for i, line in enumerate(raw.split("\n"), 1):
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) != 3:
                raise c.CompositionError(f"Línea {i}: separa secuencia, resultado y prioridad con tabuladores.")
            try:
                rank = int(parts[2])
            except ValueError as exc:
                raise c.CompositionError(f"Línea {i}: prioridad no válida.") from exc
            rules.append(dict(code=parts[0], output=parts[1], priority=rank))
        return c.parse(dict(version=1, id=ident.get_text(), name=name.get_text(), rules=rules))

    def confirm(message):
        ask = Gtk.MessageDialog(transient_for=dialog, modal=True, message_type=Gtk.MessageType.QUESTION,
                                buttons=Gtk.ButtonsType.OK_CANCEL, text=message)
        accepted = ask.run() == Gtk.ResponseType.OK
        ask.destroy()
        return accepted

    def can_leave():
        return not dirty or confirm("¿Descartar los cambios sin guardar?")

    def refresh():
        nonlocal changing
        changing = True
        selector.remove_all()
        selector.append("", "Nuevo diccionario")
        try:
            for item in c.list_ids():
                selector.append(item, item)
        except (c.CompositionError, OSError) as exc:
            error(exc)
        selector.set_active_id(previous.id if previous else "")
        changing = False

    def display(dictionary):
        nonlocal previous, dirty, changing
        changing = True
        previous = dictionary
        ident.set_text(dictionary.id if dictionary else "")
        ident.set_editable(dictionary is None)
        name.set_text(dictionary.name if dictionary else "")
        buffer.set_text("\n".join(f"{r.code}\t{r.output}\t{r.priority}" for r in dictionary.rules)
                        if dictionary else "")
        dirty = False
        changing = False
        buttons["Eliminar"].set_sensitive(dictionary is not None)
        refresh()
        status.set_text("")
        result.set_text("")

    def changed(*_):
        nonlocal dirty
        if not changing:
            dirty = True
            result.set_text("")
            status.set_text("Cambios sin guardar")

    def select(*_):
        if changing:
            return
        chosen = selector.get_active_id()
        if not can_leave():
            refresh()
            return
        try:
            display(c.get(chosen) if chosen else None)
        except (c.CompositionError, OSError) as exc:
            refresh()
            error(exc)

    def save(*_):
        try:
            dictionary = snapshot()
            c.save(dictionary, previous=previous)
            display(dictionary)
            multi, prefixes = c.ambiguities(dictionary)
            status.set_text(f"Guardado: {len(dictionary.rules)} reglas, {len(multi)} secuencias con varios candidatos, "
                            f"{len(prefixes)} prefijos compartidos.")
        except (c.CompositionError, OSError, c.PublicationError) as exc:
            error(exc)

    def choose_file(importing):
        action = Gtk.FileChooserAction.OPEN if importing else Gtk.FileChooserAction.SAVE
        picker = Gtk.FileChooserDialog(title="Importar JSON" if importing else "Exportar JSON",
                                       transient_for=dialog, action=action)
        picker.add_buttons("Cancelar", Gtk.ResponseType.CANCEL,
                           "Importar" if importing else "Exportar", Gtk.ResponseType.OK)
        if not importing:
            picker.set_do_overwrite_confirmation(True)
            picker.set_current_name(ident.get_text() + ".json")
        filename = picker.get_filename() if picker.run() == Gtk.ResponseType.OK else None
        picker.destroy()
        return filename

    def import_file(*_):
        if not can_leave():
            return
        path = choose_file(True)
        if path:
            try:
                dictionary = c.load(path)
                c.save(dictionary)
                display(dictionary)
                status.set_text("Diccionario importado.")
            except (c.CompositionError, OSError) as exc:
                error(exc)

    def export_file(*_):
        try:
            dictionary = snapshot()
            path = choose_file(False)
            if path:
                c.export(dictionary, path)
                status.set_text("Diccionario exportado.")
        except (c.CompositionError, OSError) as exc:
            error(exc)

    def remove(*_):
        if previous and confirm(f"¿Eliminar el diccionario local «{previous.name}»?"):
            try:
                c.remove(previous)
                display(None)
                status.set_text("Diccionario eliminado.")
            except (c.CompositionError, OSError) as exc:
                error(exc)

    def check(*_):
        try:
            dictionary = snapshot()
            code = preview.get_text()
            exact = c.candidates(dictionary, code)
            more = bool(code and any(r.code.startswith(code) and r.code != code for r in dictionary.rules))
            values = "   |   ".join(f"{r.output} ({r.priority})" for r in exact[:20])
            result.set_text((values or "Sin candidatos exactos") + (" · Hay secuencias más largas" if more else "")
                            + (f" · {len(exact)} candidatos en total" if len(exact) > 20 else ""))
        except (c.CompositionError, OSError) as exc:
            result.set_text(str(exc))

    check_button = Gtk.Button(label="Previsualizar")
    box.pack_start(check_button, False, False, 0)
    check_button.connect("clicked", check)
    preview.connect("activate", check)
    selector.connect("changed", select)
    for field in (ident, name, buffer):
        field.connect("changed", changed)
    buttons["Nuevo"].connect("clicked", lambda *_: display(None) if can_leave() else None)
    buttons["Guardar"].connect("clicked", save)
    buttons["Importar…"].connect("clicked", import_file)
    buttons["Exportar…"].connect("clicked", export_file)
    buttons["Eliminar"].connect("clicked", remove)
    display(None)
    dialog.show_all()
    try:
        while True:
            dialog.run()
            if can_leave():
                break
    finally:
        dialog.destroy()
