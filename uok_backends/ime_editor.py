"""GTK manager for native IBus composition engines and optional packages."""
import threading
import unicodedata
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib, Gdk, Gio
from . import ime_shortcuts, ime_probe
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



def _shortcut_settings(engine):
    if not ime.valid_engine(engine):
        raise ime.IMEError("Motor no válido.")
    path = ime_shortcuts.shortcut_path(engine)
    registry = Gio.Settings.new(ime_shortcuts.REGISTRY)
    settings = Gio.Settings.new_with_path(ime_shortcuts.ENTRY, path)
    return registry, settings, path


def _set_shortcut(engine, accelerator):
    """Use GNOME's native accelerator service, not a UOK input listener."""
    registry, settings, path = _shortcut_settings(engine)
    paths = registry.get_strv("custom-keybindings")
    command = ime_shortcuts.shortcut_command(engine)
    if path in paths and settings.get_string("command") != command:
        raise ime.IMEError("El atajo existente no pertenece a esta instalación de UOK.")
    if not accelerator:
        if path in paths and not registry.set_strv("custom-keybindings", [p for p in paths if p != path]):
            raise ime.IMEError("GNOME no permitió quitar el atajo.")
        return
    key, modifiers = Gtk.accelerator_parse(accelerator)
    if not Gtk.accelerator_valid(key, modifiers) or not modifiers & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK | Gdk.ModifierType.SUPER_MASK):
        raise ime.IMEError("Utiliza Ctrl, Alt o Super junto con otra tecla.")
    # Check the other custom bindings and native GNOME keybinding schemas.
    def same(value):
        return Gtk.accelerator_parse(value) == (key, modifiers)
    for other in paths:
        if other == path:
            continue
        entry = Gio.Settings.new_with_path("org.gnome.settings-daemon.plugins.media-keys.custom-keybinding", other)
        if same(entry.get_string("binding")):
            raise ime.IMEError("El atajo ya está asignado en GNOME.")
    source = Gio.SettingsSchemaSource.get_default()
    for name in ("org.gnome.desktop.wm.keybindings", "org.gnome.shell.keybindings", "org.gnome.settings-daemon.plugins.media-keys"):
        schema = source.lookup(name, True)
        if not schema:
            continue
        group = Gio.Settings.new(name)
        for setting in schema.list_keys():
            value = group.get_value(setting)
            if value.get_type_string() in ("s", "as"):
                items = value.unpack()
                if isinstance(items, str):
                    items = [items]
                if any(same(item) for item in items if item.startswith("<")):
                    raise ime.IMEError("El atajo ya está asignado en GNOME: " + setting)
    from . import profile_store
    for profile in profile_store.load_profiles():
        try:
            collision = ime_shortcuts.remap_collision(profile.get("shortcuts"), accelerator, Gtk)
        except ValueError:
            continue  # Invalid profiles cannot establish a valid remap collision.
        if collision:
            raise ime.IMEError("El atajo coincide con una salida de atajo UOK en «"
                               + profile.get("name", profile.get("id", "?")) + "»: " + collision)
    previous = {name: settings.get_string(name) for name in ("name", "command", "binding")}
    try:
        for name, value in (("name", "UOK · " + engine), ("command", command), ("binding", accelerator)):
            if not settings.set_string(name, value):
                raise ime.IMEError("GNOME no permitió guardar el atajo.")
        if path not in paths and not registry.set_strv("custom-keybindings", paths + [path]):
            raise ime.IMEError("GNOME no permitió registrar el atajo.")
    except ime.IMEError:
        for name, value in previous.items():
            settings.set_string(name, value)
        raise


def _edit_shortcut(parent, engine):
    registry, settings, path = _shortcut_settings(engine)
    existing = settings.get_string("binding") if path in registry.get_strv("custom-keybindings") else ""
    dialog = Gtk.Dialog(title="Atajo de activación y desactivación", transient_for=parent, modal=True)
    dialog.add_button("Cancelar", Gtk.ResponseType.CANCEL)
    dialog.add_button("Quitar asignación", Gtk.ResponseType.REJECT)
    dialog.add_button("Guardar", Gtk.ResponseType.OK)
    area = dialog.get_content_area()
    area.set_spacing(8)
    area.set_border_width(12)
    area.pack_start(Gtk.Label(label="Pulsa la combinación para alternar este método con la escritura normal.", wrap=True), False, False, 0)
    entry = Gtk.Entry(editable=False, text=Gtk.accelerator_get_label(*Gtk.accelerator_parse(existing)) if existing else "Sin asignar")
    area.pack_start(entry, False, False, 0)
    selected = [existing]
    def capture(_, event):
        mods = event.state & Gtk.accelerator_get_default_mod_mask()
        if Gtk.accelerator_valid(event.keyval, mods):
            selected[0] = Gtk.accelerator_name(event.keyval, mods)
            entry.set_text(Gtk.accelerator_get_label(event.keyval, mods))
        return True
    entry.connect("key-press-event", capture)
    dialog.show_all()
    entry.grab_focus()
    response = dialog.run()
    dialog.destroy()
    if response in (Gtk.ResponseType.OK, Gtk.ResponseType.REJECT):
        _set_shortcut(engine, selected[0] if response == Gtk.ResponseType.OK else "")
        return True
    return False

def show(parent=None):
    dialog = Gtk.Dialog(title="Métodos de entrada (IME)", transient_for=parent, modal=True)
    dialog.set_default_size(900, 600)
    close = dialog.add_button("Cerrar", Gtk.ResponseType.CLOSE)
    box = dialog.get_content_area()
    box.set_spacing(8)
    box.set_border_width(12)
    search = Gtk.SearchEntry(placeholder_text="Buscar idioma, método o paquete…")
    search_row = Gtk.Box(spacing=8)
    search_row.pack_start(search, True, True, 0)
    installed_only = Gtk.CheckButton(label="Solo instalados")
    installed_only.set_tooltip_text("Mostrar métodos instalados y diccionarios personalizados publicados")
    search_row.pack_end(installed_only, False, False, 0)
    box.pack_start(search_row, False, False, 0)
    # Columns: language, name, engine/package, state, stable row index, icon, name weight, shortcut.
    model = Gtk.ListStore(str, str, str, str, int, str, int, str)
    view = Gtk.TreeView(model=model)
    for title, column in (("Idioma", 0), ("Estado", 3), ("Atajo", 7), ("Método", 1)):
        col = Gtk.TreeViewColumn(title)
        if column == 3:
            icon = Gtk.CellRendererPixbuf()
            col.pack_start(icon, False)
            col.add_attribute(icon, "icon-name", 5)
        renderer = Gtk.CellRendererText()
        col.pack_start(renderer, True)
        col.add_attribute(renderer, "text", column)
        if column == 1:
            col.add_attribute(renderer, "weight", 6)
        col.set_resizable(True)
        view.append_column(col)
    view.set_tooltip_column(2)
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
    shortcut_button = Gtk.Button(label="Atajo…")
    controls.pack_start(shortcut_button, False, False, 0)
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
    test_controls = Gtk.Box(spacing=8)
    test_controls.pack_start(Gtk.Label(label="Comprobación de escritura", xalign=0), True, True, 0)
    direct_available = ime.gtk_ibus_module_available()
    direct_ibus = Gtk.CheckButton(label="IBus directo")
    direct_ibus.set_active(direct_available)
    direct_ibus.set_sensitive(False)
    direct_ibus.set_tooltip_text("Usar el módulo GTK de IBus solo en este campo de prueba; no cambia el resto de aplicaciones"
                                 if direct_available else "El módulo GTK de IBus no está instalado; se usa el método del escritorio.")
    test_controls.pack_end(direct_ibus, False, False, 0)
    modes_button = Gtk.Button(label="Modo de escritura…")
    test_controls.pack_end(modes_button, False, False, 0)
    box.pack_start(test_controls, False, False, 0)
    test = ime_probe.TypingProbe(Gtk, direct_available)
    box.pack_start(test.widget, False, False, 0)
    inventory = []
    current = None
    real_engine = None
    mode_text = ""
    probe_running = False
    busy = False
    supported = ime.is_gnome_wayland()
    can_packages = packages.package_actions_available()

    def update_test_context(*_):
        active = bool(current and current[0] == "ibus" and real_engine == current[1])
        direct_ibus.set_sensitive(active and direct_available)
        test.select(active and direct_ibus.get_active())

    direct_ibus.connect("toggled", update_test_context)

    def select_mode(*_):
        nonlocal busy
        if busy or not current or current[0] != "ibus":
            return
        engine = current[1]
        rows = ime.bridge.ime_properties(engine)
        if not rows:
            status.set_text("No se han recibido modos de escritura de IBus. Utiliza el selector nativo "
                            "de GNOME o actualiza UOK y vuelve a iniciar sesión.")
            return
        if engine == "anthy":
            rows = [row for row in rows if row["key"] not in ime.ANTHY_LATIN]
        chooser = Gtk.Dialog(title="Modo de escritura", transient_for=dialog, modal=True)
        chooser.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        chooser.add_button("Aplicar", Gtk.ResponseType.OK)
        area = chooser.get_content_area()
        area.set_border_width(12)
        combo = Gtk.ComboBoxText()
        for index, row in enumerate(rows):
            combo.append(str(index), ("✓ " if row["checked"] else "") + row["label"])
        combo.set_active(next((i for i, row in enumerate(rows) if row["checked"] and row["key"].startswith("InputMode.")), 0))
        area.pack_start(combo, False, False, 0)
        chooser.show_all()
        accepted = chooser.run() == Gtk.ResponseType.OK
        index = combo.get_active()
        chooser.destroy()
        if accepted and index >= 0:
            row = rows[index]
            test.grab_focus()
            busy = True
            sensitivity()
            status.set_text("Aplicando modo de escritura…")
            def finished_mode(ok):
                nonlocal busy
                busy = False
                status.set_text("Modo de escritura confirmado." if ok else
                                "IBus no confirmó el cambio de modo.")
                sensitivity()
                return False
            def worker():
                ok = ime.set_mode(engine, row["key"])
                GLib.idle_add(finished_mode, ok)
            threading.Thread(target=worker, daemon=True).start()
        test.grab_focus()

    modes_button.connect("clicked", select_mode)

    def selected():
        store, it = view.get_selection().get_selected()
        if it is None:
            return None
        index = store[it][4]
        return inventory[index] if 0 <= index < len(inventory) else None

    def can_refresh(row):
        return bool(row and current and current[0] == "xkb" and not row.ready
                    and ((row.custom and row.published) or (row.package and row.installed)))

    def stale_source(row):
        return bool(row and row.engine and row.configured and not row.present and not row.custom)

    def sensitivity(*_):
        row = selected()
        normal = bool(current and current[0] == "xkb")
        buttons["install"].set_sensitive(bool(not busy and row and
                ((row.custom and supported and not row.published) or
                 (can_packages and row.package and row.available and not row.installed))))
        buttons["uninstall"].set_sensitive(bool(not busy and supported and normal and row and
                (stale_source(row) or (row.custom and row.published) or (can_packages and row.package and row.installed))))
        buttons["install"].set_label("Publicar" if row and row.custom else "Instalar")
        buttons["uninstall"].set_label("Retirar fuente" if stale_source(row) else
                                       "Retirar publicación" if row and row.custom else "Desinstalar")
        buttons["activate"].set_sensitive(bool(not busy and supported and current and row and
                                                (row.ready or can_refresh(row))))
        buttons["activate"].set_label("Reactivar" if row and row.engine and current == ("ibus", row.engine) else "Activar")
        # Always allow returning to normal typing, irrespective of selection.
        buttons["deactivate"].set_sensitive(bool(not busy and supported and current and current[0] == "ibus"))
        modes_button.set_sensitive(bool(not busy and current and current[0] == "ibus" and real_engine == current[1]))
        update_test_context()
        shortcut_button.set_sensitive(bool(not busy and supported and row and row.engine and row.ready))
        refresh_button.set_sensitive(not busy)
        custom_button.set_sensitive(not busy)
        close.set_sensitive(not busy)

    def filter_rows(*_, keep=None):
        if keep is None:
            row = selected()
            keep = (row.engine, row.package) if row else None
        query = _normalized(search.get_text()).split()
        model.clear()
        shortcuts = ime_shortcuts.assigned_shortcuts(
            row.engine for row in inventory if row.engine and row.present) if supported else {}
        for index, row in enumerate(inventory):
            shortcut = shortcuts.get(row.engine, "")
            text = _search_text(row) + " " + _normalized(shortcut)
            if not all(word in text for word in query):
                continue
            if installed_only.get_active() and not row.present:
                continue
            state, icon = packages.display_state(row, current, real_engine)
            it = model.append((row.language, row.label, row.engine or row.package,
                               state, index, icon or None, 700 if row.present else 400, shortcut))
            if keep == (row.engine, row.package):
                view.get_selection().select_iter(it)
        # Packages initially have no engine ID; preserve selection when a
        # single real engine becomes visible after the refresh.
        if view.get_selection().get_selected()[1] is None and keep and len(keep) == 2 and keep[1]:
            matches = [it for it in model if it[4] < len(inventory) and inventory[it[4]].package == keep[1]]
            if len(matches) == 1:
                view.get_selection().select_path(matches[0].path)
        if view.get_selection().get_selected()[1] is None and not query and current and current[0] == "ibus":
            active = next((it for it in model if it[4] < len(inventory)
                           and inventory[it[4]].engine == current[1]), None)
            if active is not None:
                view.get_selection().select_path(active.path)
                view.scroll_to_cell(active.path, None, False, 0, 0)
        if current and current[0] == "xkb":
            active_label.set_text("Escritura normal · " + current[1])
        elif current and current[0] == "ibus":
            active_label.set_text(("Método activo · " if real_engine == current[1] else
                                   "Fuente seleccionada · IBus no confirmado · ") + current[1]
                                  + (" · " + mode_text if mode_text else ""))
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
            GLib.idle_add(loaded, result, ime.current_engine() if result[2] and result[2][0] == "ibus" else None)

        def loaded(result, engine):
            nonlocal inventory, current, busy, real_engine, mode_text
            mode_text = ""
            real_engine = engine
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
        remove_stale = operation == "uninstall" and stale_source(row)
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
        if remove_stale:
            confirm = Gtk.MessageDialog(transient_for=dialog, modal=True,
                message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.OK_CANCEL,
                text="¿Retirar la fuente no disponible " + row.label + "?",
                secondary_text="Solo se quitará la fuente de GNOME; no se desinstalará ningún paquete.")
            accepted = confirm.run() == Gtk.ResponseType.OK
            confirm.destroy()
            if not accepted:
                return
        elif operation in ("install", "uninstall") and row.custom:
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
                                "configuradas y se recargará IBus en tu sesión, sin borrar diccionarios personales ni otros paquetes."
                                if remove else "Se utilizarán los repositorios APT configurados y la autorización del sistema."))
            accepted = confirm.run() == Gtk.ResponseType.OK
            confirm.destroy()
            if not accepted:
                return
        busy = True
        sensitivity()
        status.set_text("Operación en curso…")

        def worker():
            operation_ok = False
            try:
                if operation == "deactivate":
                    result = ime.deactivate()
                elif remove_stale:
                    result = ime.remove(row.engine)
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
                operation_ok = result.ok
            except (ime.IMEError, OSError, ValueError, c.PublicationError) as exc:
                detail = str(exc)
            try:
                state = packages.catalog()
            except (ime.IMEError, OSError, ValueError, c.PublicationError) as exc:
                state = ([], str(exc), None)
            GLib.idle_add(finished, state, detail, ime.current_engine() if state[2] and state[2][0] == "ibus" else None, operation_ok)

        def finished(state, detail, engine, operation_ok):
            nonlocal inventory, current, busy, real_engine, mode_text
            mode_text = ""
            real_engine = engine
            previous = selected()
            keep = (previous.engine, previous.package) if previous else ("", "", "")
            inventory, warning, current = state
            busy = False
            status.set_text(" ".join(filter(None, (detail, warning))))
            filter_rows(keep=keep)
            if operation in ("activate", "deactivate"):
                test.grab_focus()
                if (operation_ok and operation == "activate" and current == ("ibus", "anthy")
                        and real_engine == "anthy" and row and (row.engine == "anthy" or row.package == "ibus-anthy")):
                    # Properties may only appear after the input context is focused.
                    def confirm_after_focus():
                        nonlocal busy
                        if not dialog.get_visible() or busy or current != ("ibus", "anthy"):
                            return False
                        busy = True
                        sensitivity()
                        def finish_composition(detail):
                            nonlocal busy
                            busy = False
                            status.set_text(detail)
                            sensitivity()
                            return False
                        def worker():
                            detail = ime.ensure_composition("anthy")
                            GLib.idle_add(finish_composition, detail)
                        threading.Thread(target=worker, daemon=True).start()
                        return False
                    GLib.timeout_add(200, confirm_after_focus)
            return False

        threading.Thread(target=worker, daemon=True).start()

    # Update active status after an external GNOME switch without changing the catalog.
    def check_current():
        nonlocal probe_running
        if busy or not supported or probe_running:
            return True
        probe_running = True
        def worker():
            observed = ime.bridge.current_source()
            engine = ime.current_engine() if observed and observed[0] == "ibus" else None
            mode = ime.mode_description(engine, ime.bridge.ime_properties(engine)) if engine == "anthy" else ""
            GLib.idle_add(observed_state, observed, engine, mode)
        def observed_state(observed, engine, mode):
            nonlocal current, real_engine, mode_text, probe_running
            probe_running = False
            if busy or not dialog.get_visible():
                return False
            if (observed, engine, mode) != (current, real_engine, mode_text):
                current, real_engine, mode_text = observed, engine, mode
                filter_rows()
            return False
        threading.Thread(target=worker, daemon=True).start()
        return True

    def edit_shortcut(*_):
        row = selected()
        if not row or not row.engine:
            return
        try:
            if _edit_shortcut(dialog, row.engine):
                filter_rows(keep=(row.engine, row.package))
                status.set_text("Atajo de conmutación actualizado en GNOME.")
        except (ime.IMEError, GLib.Error, ValueError) as exc:
            status.set_text(str(exc))

    shortcut_button.connect("clicked", edit_shortcut)
    for operation, button in buttons.items():
        button.connect("clicked", perform, operation)
    view.get_selection().connect("changed", sensitivity)
    search.connect("search-changed", filter_rows)
    installed_only.connect("toggled", filter_rows)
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
