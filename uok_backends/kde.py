from uok_backends.session import desktop_text
from uok_backends._x11_common import install_x11_source_wrappers, popen_first


def _is_kde():
    text = desktop_text()
    return "kde" in text or "plasma" in text


def _open_kde_keyboard_settings(app, base_open_keyboard_settings=None, _item=None):
    if not _is_kde():
        if base_open_keyboard_settings is not None:
            return base_open_keyboard_settings(_item)
        return
    return popen_first(
        app,
        [
            ["kcmshell6", "kcm_keyboard"],
            ["kcmshell5", "kcm_keyboard"],
            ["systemsettings", "kcm_keyboard"],
            ["systemsettings6", "kcm_keyboard"],
            ["systemsettings5", "kcm_keyboard"],
        ],
        "No se pudo abrir la configuración de teclado de KDE.",
    )


def install(app):
    base_open_keyboard_settings = getattr(app, "abrir_ajustes_teclado", None)

    def abrir_ajustes_teclado(_item=None):
        return _open_kde_keyboard_settings(app, base_open_keyboard_settings, _item)

    app.uok_is_kde = _is_kde
    app.uok_kde_desktop_name = desktop_text
    app.abrir_ajustes_teclado = abrir_ajustes_teclado
    install_x11_source_wrappers(app, _is_kde, "KDE")
