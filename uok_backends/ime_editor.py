"""GTK manager for existing native IBus composition engines."""
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk
from . import ime


def show(parent=None):
    dialog = Gtk.Dialog(title="Métodos de entrada (IME)", transient_for=parent, modal=True)
    dialog.set_default_size(710, 470)
    dialog.add_button("Cerrar", Gtk.ResponseType.CLOSE)
    box = dialog.get_content_area()
    box.set_spacing(8)
    box.set_border_width(12)
    description = Gtk.Label(label="Motores instalados para escribir mediante composición, por ejemplo chino, japonés o coreano.", wrap=True, xalign=0)
    box.pack_start(description, False, False, 0)
    search = Gtk.SearchEntry(placeholder_text="Buscar idioma, motor o identificador…")
    box.pack_start(search, False, False, 0)
    model = Gtk.ListStore(str, str, str, str, bool, bool)
    view = Gtk.TreeView(model=model)
    for title, column in (("Idioma", 0), ("Método", 1), ("Identificador", 2), ("Estado", 3)):
        col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=column)
        col.set_resizable(True)
        view.append_column(col)
    scroll = Gtk.ScrolledWindow()
    scroll.add(view)
    box.pack_start(scroll, True, True, 0)
    controls = Gtk.Box(spacing=8)
    buttons = {}
    for operation, label in (("add", "Añadir"), ("activate", "Activar"), ("remove", "Quitar de las fuentes")):
        button = Gtk.Button(label=label)
        controls.pack_start(button, False, False, 0)
        buttons[operation] = button
    refresh_button = Gtk.Button(label="Actualizar")
    controls.pack_end(refresh_button, False, False, 0)
    box.pack_start(controls, False, False, 0)
    status = Gtk.Label(xalign=0, wrap=True)
    box.pack_start(status, False, False, 0)
    test = Gtk.Entry(placeholder_text="Prueba aquí la composición con el método activo…")
    box.pack_start(test, False, False, 0)
    inventory = []

    def selected():
        store, it = view.get_selection().get_selected()
        return store[it] if it is not None else None

    def sensitivity(*_):
        row = selected()
        supported = ime.is_gnome_wayland()
        buttons["add"].set_sensitive(bool(supported and row and row[4] and not row[5]))
        buttons["activate"].set_sensitive(bool(supported and row and row[5]))
        buttons["remove"].set_sensitive(bool(supported and row and row[5]))

    def filter_rows(*_):
        query = search.get_text().casefold().split()
        model.clear()
        for engine, installed, configured in inventory:
            text = " ".join((engine.language, engine.label, engine.id)).casefold()
            if all(word in text for word in query):
                state = "Añadido" if configured and installed else "Añadido · no confirmado" if configured else "Disponible"
                model.append((engine.language, engine.label, engine.id, state, installed, configured))
        sensitivity()

    def reload(*_):
        nonlocal inventory
        try:
            inventory, warning = ime.inventory()
            status.set_text(warning or ("Selecciona un método de entrada." if inventory else
                        "No se detectaron motores. Instala el motor IBus correspondiente a tu idioma."))
            if not ime.is_gnome_wayland():
                status.set_text("Catálogo de IBus; la gestión nativa está disponible por ahora en GNOME Wayland.")
        except ime.IMEError as exc:
            inventory = []
            status.set_text(str(exc))
        filter_rows()

    def perform(_, operation):
        row = selected()
        if row is None:
            return
        engine = row[2]
        if operation == "remove":
            confirm = Gtk.MessageDialog(transient_for=dialog, modal=True,
                message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.OK_CANCEL,
                text="¿Quitar este método de las fuentes de entrada?",
                secondary_text=f"{engine} seguirá instalado; no se borrarán sus diccionarios.")
            accepted = confirm.run() == Gtk.ResponseType.OK
            confirm.destroy()
            if not accepted:
                return
        try:
            result = getattr(ime, operation)(engine)
            reload()
            status.set_text(result.message)
            if operation == "activate":
                test.grab_focus()
        except ime.IMEError as exc:
            reload()
            status.set_text(str(exc))

    for operation, button in buttons.items():
        button.connect("clicked", perform, operation)
    view.get_selection().connect("changed", sensitivity)
    search.connect("search-changed", filter_rows)
    refresh_button.connect("clicked", reload)
    reload()
    dialog.show_all()
    try:
        dialog.run()
    finally:
        dialog.destroy()
