from uok_backends.session import desktop_text
from uok_backends._x11_common import install_x11_source_wrappers, popen_first


def _is_lxqt():
    return "lxqt" in desktop_text()


def _open_lxqt_keyboard_settings(app, base_open_keyboard_settings=None, _item=None):
    if not _is_lxqt():
        if base_open_keyboard_settings is not None:
            return base_open_keyboard_settings(_item)
        return
    return popen_first(
        app,
        [
            ["lxqt-config-input"],
            ["lxqt-config", "input"],
            ["lxqt-config"],
        ],
        "No se pudo abrir la configuración de teclado de LXQt.",
    )


def install(app):
    base_open_keyboard_settings = getattr(app, "abrir_ajustes_teclado", None)

    def abrir_ajustes_teclado(_item=None):
        return _open_lxqt_keyboard_settings(app, base_open_keyboard_settings, _item)

    app.uok_is_lxqt = _is_lxqt
    app.abrir_ajustes_teclado = abrir_ajustes_teclado
    install_x11_source_wrappers(app, _is_lxqt, "LXQt")
