"""GTK manager for native IBus composition engines and optional packages."""
import threading
import unicodedata
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib
from . import ime, ime_packages as packages, composition as c, composition_native as native


def _normalized(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text.casefold())
                   if not unicodedata.combining(c))


LANGUAGES = {
    "chinese": "chino mandarín cantonés", "japanese": "japonés", "korean": "coreano",
    "vietnamese": "vietnamita", "thai": "tailandés", "bengali": "bengalí",
    "multilingual": "multilingüe", "arabic": "árabe", "tibetan": "tibetano",
}


def _search_text(row):
    aliases = " ".join(spanish for english, spanish in LANGUAGES.items()
                       if english in row.language.casefold())
    return _normalized(" ".join((row.language, aliases, row.label, row.engine, row.package)))


def show(parent=None):
    dialog = Gtk.Dialog(title="Métodos de entrada (IME)", transient_for=parent, modal=True)
    dialog.set_default_size(900, 600)
    close = dialog.add_button("Cerrar", Gtk.ResponseType.CLOSE)
    box = dialog.get_content_area()
    box.set_spacing(8)
    box.set_border_width(12)
    search = Gtk.SearchEntry(placeholder_text="Buscar idioma, método o paquete…")
    box.pack_start(search, False, False, 0)
    # Columns: language, name, engine/package, state, stable row index.
    model = Gtk.ListStore(str, str, str, str, int)
    view = Gtk.TreeView(model=model)
    for title, column in (("Idioma", 0), ("Método", 1), ("Estado", 3), ("Identificador / paquete", 2)):
        col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=column)
        col.set_resizable(True)
        view.append_column(col)
    scroll = Gtk.ScrolledWindow()
    scroll.add(view)
    box.pack_start(scroll, True, True, 0)
    controls = Gtk.Box(spacing=8)
    buttons = {}
    for operation, label in (("install", "Instalar"), ("uninstall", "Desinstalar"),
                             ("activate", "Activar"), ("deactivate", "Desactivar")):
        button = Gtk.Button(label=label)
        controls.pack_start(button, False, False, 0)
        buttons[operation] = button
    refresh_button = Gtk.Button(label="Actualizar")
    controls.pack_end(refresh_button, False, False, 0)
    custom_button = Gtk.Button(label="Métodos personalizados…")
    controls.pack_end(custom_button, False, False, 0)
    def open_custom(*_):
        from . import composition_editor
        composition_editor.show(dialog)
        reload()
    custom_button.connect("clicked", open_custom)
    box.pack_start(controls, False, False, 0)
    active_label = Gtk.Label(xalign=0, wrap=True)
    box.pack_start(active_label, False, False, 0)
    status = Gtk.Label(xalign=0, wrap=True)
    box.pack_start(status, False, False, 0)
    box.pack_start(Gtk.Label(label="Comprobación de escritura", xalign=0), False, False, 0)
    test = Gtk.Entry(placeholder_text="Escribe aquí para probar el método activo…")
    box.pack_start(test, False, False, 0)
    inventory = []
    current = None
    busy = False
    supported = ime.is_gnome_wayland()
    can_packages = packages.package_actions_available()

    def selected():
        store, it = view.get_selection().get_selected()
        if it is None:
            return None
        index = store[it][4]
        return inventory[index] if 0 <= index < len(inventory) else None

    def can_refresh(row):
        return bool(row and current and current[0] == "xkb" and not row.ready
                    and ((row.custom and row.published) or (row.package and row.installed)))

    def sensitivity(*_):
        row = selected()
        normal = bool(current and current[0] == "xkb")
        buttons["install"].set_sensitive(bool(not busy and row and
                ((row.custom and supported and not row.published) or
                 (can_packages and row.package and row.available and not row.installed))))
        buttons["uninstall"].set_sensitive(bool(not busy and supported and normal and row and
                ((row.custom and row.published) or (can_packages and row.package and row.installed))))
        buttons["install"].set_label("Publicar" if row and row.custom else "Instalar")
        buttons["uninstall"].set_label("Retirar publicación" if row and row.custom else "Desinstalar")
        buttons["activate"].set_sensitive(bool(not busy and supported and current and row and
                                                (row.ready or can_refresh(row)) and current != ("ibus", row.engine)))
        # Always allow returning to normal typing, irrespective of selection.
        buttons["deactivate"].set_sensitive(bool(not busy and supported and current and current[0] == "ibus"))
        refresh_button.set_sensitive(not busy)
        custom_button.set_sensitive(not busy)
        close.set_sensitive(not busy)

    def filter_rows(*_, keep=None):
        if keep is None:
            row = selected()
            keep = (row.engine, row.package) if row else None
        query = _normalized(search.get_text()).split()
        model.clear()
        for index, row in enumerate(inventory):
            text = _search_text(row)
            if not all(word in text for word in query):
                continue
            if row.engine and current == ("ibus", row.engine):
                state = "Activo"
            elif row.custom:
                state = "Publicado" if row.ready else "Publicado · pendiente de IBus o cambios" if row.published else "Diccionario local"
            elif row.installed:
                state = "Instalado" if row.ready else "Pendiente de IBus"
            elif row.configured:
                state = "Configurado · no disponible"
            else:
                state = "Disponible para instalar"
            it = model.append((row.language, row.label, row.engine or row.package, state, index))
            if keep == (row.engine, row.package):
                view.get_selection().select_iter(it)
        # Packages initially have no engine ID; preserve selection when a
        # single real engine becomes visible after the refresh.
        if view.get_selection().get_selected()[1] is None and keep and len(keep) == 2 and keep[1]:
            matches = [it for it in model if it[4] < len(inventory) and inventory[it[4]].package == keep[1]]
            if len(matches) == 1:
                view.get_selection().select_path(matches[0].path)
        if current and current[0] == "xkb":
            active_label.set_text("Escritura normal · " + current[1])
        elif current and current[0] == "ibus":
            active_label.set_text("Método activo · " + current[1])
        else:
            active_label.set_text("Fuente activa no verificada")
        sensitivity()

    def reload(*_):
        nonlocal inventory, current, busy
        if busy:
            return
        busy = True
        sensitivity()
        status.set_text("Consultando motores y paquetes locales…")

        def worker():
            try:
                result = packages.catalog()
            except (ime.IMEError, OSError, ValueError, c.PublicationError) as exc:
                result = ([], str(exc), None)
            GLib.idle_add(loaded, result)

        def loaded(result):
            nonlocal inventory, current, busy
            previous = selected()
            keep = (previous.engine, previous.package) if previous else ("", "", "")
            inventory, warning, current = result
            busy = False
            notes = [warning]
            if not supported:
                notes.append("La activación y retirada protegida requieren GNOME Wayland.")
            if not can_packages:
                notes.append("Instalar/desinstalar requiere APT, dpkg y pkexec.")
            status.set_text(" ".join(note for note in notes if note))
            filter_rows(keep=keep)
            return False

        threading.Thread(target=worker, daemon=True).start()

    def perform(_, operation):
        nonlocal busy
        row = selected()
        if busy or (not row and operation != "deactivate"):
            return
        ident = row.package if operation in ("install", "uninstall") else row.engine if row else ""
        refresh_needed = operation == "activate" and can_refresh(row)
        if refresh_needed:
            confirm = Gtk.MessageDialog(transient_for=dialog, modal=True,
                message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.OK_CANCEL,
                text="¿Recargar IBus y activar " + row.label + "?",
                secondary_text="El método está instalado, pero IBus aún no lo anuncia. Se actualizará el catálogo "
                               "y se reiniciará IBus en tu sesión. Puede interrumpir brevemente la escritura; "
                               "no se cambiarán las fuentes configuradas durante la recarga.")
            accepted = confirm.run() == Gtk.ResponseType.OK
            confirm.destroy()
            if not accepted:
                return
        if operation in ("install", "uninstall") and row.custom:
            ident = row.custom
            confirm = Gtk.MessageDialog(transient_for=dialog, modal=True,
                message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.OK_CANCEL,
                text=("¿Retirar la publicación de " if operation == "uninstall" else "¿Publicar ") + row.label + "?",
                secondary_text="Se utilizará m17n en el directorio de usuario. No se modificarán paquetes del sistema.")
            accepted = confirm.run() == Gtk.ResponseType.OK
            confirm.destroy()
            if not accepted:
                return
        elif operation in ("install", "uninstall"):
            remove = operation == "uninstall"
            confirm = Gtk.MessageDialog(transient_for=dialog, modal=True,
                message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.OK_CANCEL,
                text=("¿Desinstalar " if remove else "¿Instalar ") + ident + "?",
                secondary_text=("El paquete puede proporcionar varios métodos. Se retirarán sus fuentes "
                                "configuradas, sin borrar diccionarios personales ni otros paquetes."
                                if remove else "Se utilizarán los repositorios APT configurados y la autorización del sistema."))
            accepted = confirm.run() == Gtk.ResponseType.OK
            confirm.destroy()
            if not accepted:
                return
        busy = True
        sensitivity()
        status.set_text("Operación en curso…")

        def worker():
            try:
                if operation == "deactivate":
                    result = ime.deactivate()
                elif refresh_needed and row.custom:
                    result = native.activate(row.custom, refresh=True)
                elif refresh_needed:
                    result = packages.activate_package(row.package, row.engine or None)
                elif row and row.custom:
                    result = {"install": native.publish, "uninstall": native.unpublish,
                              "activate": native.activate}[operation](row.custom)
                elif operation == "activate":
                    result = ime.activate(ident)
                else:
                    result = getattr(packages, operation)(ident)
                detail = result.message
            except (ime.IMEError, OSError, ValueError, c.PublicationError) as exc:
                detail = str(exc)
            try:
                state = packages.catalog()
            except (ime.IMEError, OSError, ValueError, c.PublicationError) as exc:
                state = ([], str(exc), None)
            GLib.idle_add(finished, state, detail)

        def finished(state, detail):
            nonlocal inventory, current, busy
            previous = selected()
            keep = (previous.engine, previous.package) if previous else ("", "", "")
            inventory, warning, current = state
            busy = False
            status.set_text(" ".join(filter(None, (detail, warning))))
            filter_rows(keep=keep)
            if operation in ("activate", "deactivate"):
                test.grab_focus()
            return False

        threading.Thread(target=worker, daemon=True).start()

    # Update active status after an external GNOME switch without changing the catalog.
    def check_current():
        nonlocal current
        if not busy and supported:
            observed = ime.bridge.current_source()
            if observed != current:
                current = observed
                filter_rows()
        return True

    for operation, button in buttons.items():
        button.connect("clicked", perform, operation)
    view.get_selection().connect("changed", sensitivity)
    search.connect("search-changed", filter_rows)
    refresh_button.connect("clicked", reload)
    dialog.connect("delete-event", lambda *_: busy)
    dialog.show_all()
    reload()
    timer = GLib.timeout_add_seconds(2, check_current)
    try:
        # The close button and window manager cannot abandon a package action.
        while True:
            dialog.run()
            if not busy:
                break
    finally:
        GLib.source_remove(timer)
        dialog.destroy()
