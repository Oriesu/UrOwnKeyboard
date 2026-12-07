from uok_backends.session import desktop_text
from uok_backends._x11_common import install_x11_source_wrappers, popen_first


def _is_xfce():
    return "xfce" in desktop_text()


def _open_xfce_keyboard_settings(app, base_open_keyboard_settings=None, _item=None):
    if not _is_xfce():
        if base_open_keyboard_settings is not None:
            return base_open_keyboard_settings(_item)
        return
    return popen_first(
        app,
        [
            ["xfce4-keyboard-settings"],
            ["xfce4-settings-manager", "keyboard"],
            ["xfce4-settings-manager"],
        ],
        "No se pudo abrir la configuración de teclado de XFCE.",
    )


def install(app):
    base_open_keyboard_settings = getattr(app, "abrir_ajustes_teclado", None)

    def abrir_ajustes_teclado(_item=None):
        return _open_xfce_keyboard_settings(app, base_open_keyboard_settings, _item)

    app.uok_is_xfce = _is_xfce
    app.abrir_ajustes_teclado = abrir_ajustes_teclado
    install_x11_source_wrappers(app, _is_xfce, "XFCE")
