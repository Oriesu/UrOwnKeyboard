import json
import shlex
import subprocess
import sys
from pathlib import Path
from uok_backends.profile_store import load_profiles as profile_store_load_profiles, delete_file_if_safe
from uok_backends.system_xkb_install import remove_profile_system_layout
from uok_backends.session import is_gnome_wayland
from uok_backends import user_xkb, profile_removal

_APP = None

def _restart_indicator():
    # Nunca cerramos/reiniciamos el indicador después de añadir/importar/borrar.
    # En pruebas Wayland, cerrar el proceso hacía parecer que la operación fallaba
    # aunque el perfil se hubiera creado. Refrescamos el menú in-process y, si no
    # se puede, dejamos el indicador abierto y mostramos una notificación.
    if _APP is not None and hasattr(_APP, "refrescar_menu_indicador"):
        try:
            return _APP.refrescar_menu_indicador()
        except Exception as exc:
            try:
                _APP.notify("UrOwnKeyboard", f"Configuración añadida, pero no se pudo refrescar el menú: {exc}")
            except Exception:
                pass
            return False
    return False

def profile_name(profile):
    return profile.get("name") or profile.get("id") or "perfil UOK"

def profile_is_custom_xkb(profile):
    return profile.get("type") != "gnome-source"

def unsupported_gnome_wayland_message(profile):
    name = profile_name(profile)
    return ("Este perfil UOK usa una distribución XKB propia.\n\n""En GNOME Wayland UOK todavía no puede aplicar perfiles XKB personalizados "
        "con setxkbmap/xkbcomp, porque no cambian el layout real del compositor.\n\n"f"Perfil no aplicado: {name}\n\n"
        "Usa GNOME X11 para perfiles propios, o instala esta distribución como ""fuente XKB del sistema/GNOME.")

def load_profiles():
    return profile_store_load_profiles(PROFILES)

def crear_layout_visual(_):
    editor = HOME / ".local" / "bin" / "uok-layout-editor.py"
    if not editor.exists():
        editor = Path(_APP.__file__).resolve().with_name("uok-layout-editor.py") if _APP else Path(__file__).resolve().parent.parent / "uok-layout-editor.py"
    run(f'{shlex.quote(str(editor))} || notify-send "Keyboard" "Could not open layout editor"')

def importar_configuracion(_):
    try:
        name = sh('zenity --entry '
            '--title="Import keyboard" '
            '--text="Configuration name:" '
            '|| true')
        if not name:
            return
        xkb_file = sh('zenity --file-selection '
            '--title="Select XKB / symbols file" '
            '|| true')
        if not xkb_file:
            return
        local = Path(_APP.__file__).resolve().with_name("uok") if _APP else Path(__file__).resolve().parent.parent / "uok"
        cmd = [sys.executable, str(local)] if local.is_file() else ["uok"]
        result = subprocess.run(cmd + ["import", "--name", name, "--xkb", xkb_file, "--print-id"],
                                capture_output=True, text=True)
        if result.returncode:
            raise ValueError((result.stderr or result.stdout).strip() or "Error al publicar")
        notify("Keyboard", result.stderr.strip() or f"Configuration {result.stdout.strip()} imported")
        _restart_indicator()
    except Exception as exc:
        try:
            notify("UrOwnKeyboard", f"No se pudo añadir la configuración: {exc}")
        except Exception:
            pass
        try:
            if _APP is not None and hasattr(_APP, "show_error"):
                _APP.show_error("UrOwnKeyboard", f"No se pudo añadir la configuración.\n\n{exc}")
        except Exception:
            pass
        return

def borrar_si_seguro(path_str):
    delete_file_if_safe(path_str, extra_allowed_dirs=(USER_XKB, XKB_DIR))

def uok_profile_is_current(profile):
    if not profile or not CURRENT_PROFILE.exists():
        return False
    try:
        current = json.loads(CURRENT_PROFILE.read_text(encoding="utf-8"))
    except Exception:
        return False
    return (current.get("type") == "imported-profile"
        and current.get("id")
        and current.get("id") == profile.get("id"))

def uok_safe_before_delete_profile(profile):
    if is_gnome_wayland():
        # Publication and configured-source guards run before this function.
        return True
    if not uok_profile_is_current(profile):
        return True
    # Luego cambiar a un XKB seguro.
    run_menu_cmd(["setxkbmap", "es"])
    # Y eliminar el marcador de perfil activo para que el arranque no intente reactivarlo.
    try:
        if CURRENT_PROFILE.exists():
            CURRENT_PROFILE.unlink()
    except Exception:
        pass
    return True

def eliminar_configuracion(_):
    profiles = load_profiles()
    if not profiles:
        notify("Keyboard", "There are no imported configurations to delete")
        return
    opciones = []
    for profile in profiles:
        opciones.append(profile["id"])
        opciones.append(profile["name"])
    quoted_options = " ".join(shlex.quote(x) for x in opciones)
    cmd = ('zenity --list ''--title="Delete configuration" ''--text="Select the configuration you want to delete:" ''--column="ID" ''--column="Name" '
        '--hide-column=1 ''--print-column=1 'f'{quoted_options} ''|| true')
    selected_id = sh(cmd)
    if not selected_id:
        return
    profile = next((p for p in profiles if p["id"] == selected_id), None)
    if not profile:
        return
    confirm = sh('zenity --question ''--title="Delete configuration" 'f'--text={shlex.quote("Delete configuration “" + profile["name"] + "”?")} '
        '&& echo yes || true')
    if confirm != "yes":
        return
    try:
        if user_xkb.publication_exists(profile):
            profile_removal.prepare_delete(profile)
    except (user_xkb.PublicationError, OSError) as exc:
        notify("UrOwnKeyboard", str(exc))
        return
    if is_gnome_wayland() or profile.get("wayland_ready") or profile.get("system_xkb_id"):
        try:
            cleanup = remove_profile_system_layout(profile)
        except Exception as exc:
            notify("UrOwnKeyboard", f"Eliminación bloqueada; perfil conservado: {exc}")
            return
        if not cleanup.ok:
            notify("UrOwnKeyboard", f"Eliminación bloqueada; perfil conservado: {cleanup.message}")
            return
    if not uok_safe_before_delete_profile(profile):
        return
    try:
        profile_removal.prepare_delete(profile)
        profile_removal.remove_local_profile(profile, PROFILES, USER_XKB, XKB_DIR)
    except (user_xkb.PublicationError, OSError) as exc:
        notify("UrOwnKeyboard", "Eliminación no completada: " + str(exc))
        return
    notify("Keyboard", f"Configuration {profile['name']} deleted")
    _restart_indicator()

def get_current_profile():
    if is_gnome_wayland():
        from uok_backends import gnome_wayland
        source = gnome_wayland.current_source()
        if source is None:
            return None
        kind, sid = source
        for profile in load_profiles():
            try:
                if kind == "xkb" and user_xkb.published_source_id(profile) == sid:
                    return dict(profile, type="imported-profile", system_xkb_id=sid)
            except (user_xkb.PublicationError, OSError):
                continue
        return {"type": "gnome-source", "source_type": kind, "source_id": sid, "name": sid}
    if CURRENT_PROFILE.exists():
        try:
            return json.loads(CURRENT_PROFILE.read_text())
        except Exception:
            return None
    return None

def get_xkb_spec_actual():
    if is_gnome_wayland():
        from uok_backends import gnome_wayland
        source = gnome_wayland.current_source()
        return source[1] if source and source[0] == "xkb" else ""
    profile = get_current_profile()
    if profile and profile.get("type") == "imported-profile" and profile.get("id"):
        # Para gkbd-keyboard-display en GNOME Wayland hace falta el ID técnico
        # instalado como layout de sistema. El perfil visible sigue siendo UOK.
        return profile.get("system_xkb_id") or profile["id"]
    query = sh("setxkbmap -query")
    layout = ""
    variant = ""
    for line in query.splitlines():
        if line.startswith("layout:"):
            layout = line.split(":", 1)[1].strip().split(",")[0]
        elif line.startswith("variant:"):
            variant = line.split(":", 1)[1].strip().split(",")[0]
    if not layout:
        return ""
    if variant:
        return f"{layout}({variant})"
    return layout

def mostrar_distribucion_actual(_):
    """Use our viewer for user layouts instead of the system-only gkbd registry."""
    import sys
    try:
        profile = get_current_profile()
        editor = Path(_APP.__file__).resolve().with_name("uok-layout-editor.py") if _APP else Path(__file__).resolve().parent.parent / "uok-layout-editor.py"
        if not editor.is_file():
            raise ValueError("Visual editor not installed")
        if profile and profile.get("source_type") == "ibus":
            args = ["--ime"]
        elif profile and profile.get("type") == "imported-profile" and profile.get("id"):
            args = ["--view-profile", profile["id"]]
        else:
            from uok_backends.source_utils import source_id_to_include
            spec = get_xkb_spec_actual()
            if not spec:
                raise ValueError("Could not detect the current XKB layout")
            args = ["--view-source", source_id_to_include(spec)]
        subprocess.Popen([sys.executable, str(editor), *args], start_new_session=True)
    except (OSError, ValueError) as exc:
        notify("Keyboard", str(exc))

def mostrar_texto(title, content):
    try:
        proc = subprocess.Popen(["zenity","--text-info",f"--title={title}","--width=900","--height=700","--font=monospace"],stdin=subprocess.PIPE,
            text=True)
        if proc.stdin:
            proc.stdin.write(content)
            proc.stdin.close()
    except Exception:
        notify("Keyboard", "Could not open the information window")

def full_configuration_text():
    """Read-only report: distinguish saved, published and confirmed live state."""
    from uok_backends import gnome_wayland, manual_shortcuts, session

    info = []
    def section(title):
        info.extend(("", title, "=" * 80))
    def file_content(path):
        info.append(str(path))
        try:
            info.append(Path(path).read_text(encoding="utf-8"))
        except (OSError, UnicodeError) as exc:
            info.append(f"Could not read file: {exc}")

    profiles = load_profiles()
    publications = {}
    for position, profile in enumerate(profiles):
        try:
            sid = user_xkb.published_source_id(profile)
            publications[position] = (sid, "Published: " + sid if sid else "Local only")
        except (user_xkb.PublicationError, OSError, ValueError) as exc:
            publications[position] = (None, f"Publication not verified: {exc}")

    section("CURRENT CONFIGURATION")
    info.append("Report format: UOK v2")
    info.append(f"Session: {session.session_type() or 'unknown'}")
    wayland = is_gnome_wayland()
    if wayland:
        source = gnome_wayland.current_source()
        info.append("GNOME active source: " + (" / ".join(source) if source else "Unknown (bridge unavailable)"))
        matches = [p for i, p in enumerate(profiles)
                   if source and source[0] == "xkb" and publications[i][0] == source[1]]
        active = matches[0] if len(matches) == 1 else None
        if source and source[0] == "ibus":
            info.append("Active input method (IBus): " + source[1] + " — native composition, not an XKB profile.")
        info.append("setxkbmap omitted: XWayland does not describe the native Wayland layout.")
    else:
        saved = get_current_profile()
        matches = [p for p in profiles if saved and saved.get("type") == "imported-profile"
                   and saved.get("id") and p.get("id") == saved.get("id")]
        active = matches[0] if len(matches) == 1 else None
        if saved:
            info.append(f"Last UOK selection (not live verification): {saved.get('name', 'unknown')}")
        if session.is_wayland():
            info.append("Native Wayland active layout not verified by this backend.")
        else:
            info.append("setxkbmap -query (X11 properties; may differ from a custom loaded keymap):")
            try:
                info.append(subprocess.check_output(["setxkbmap", "-query"], text=True, timeout=5).strip())
            except Exception:
                info.append("Could not read setxkbmap -query.")

    section("UOK PROFILE INVENTORY")
    if not profiles:
        info.append("No local UOK profiles.")
    for i, profile in enumerate(profiles):
        marker = " [active]" if profile is active and wayland else " [last selected]" if profile is active else ""
        info.append(f"{profile_name(profile)} ({profile.get('id', '?')}){marker} — {publications[i][1]}")

    if active is None:
        info.append("No uniquely identified current UOK profile. Available profiles are detailed below.")

    # Include every custom distribution, current one first.
    ordered = sorted(enumerate(profiles), key=lambda item: item[1] is not active)
    for i, profile in ordered:
        sid, status = publications[i]
        section("UR OWN KEYBOARD PROFILE: " + profile_name(profile))
        info.extend((f"ID: {profile.get('id', '?')}", f"Type: {profile.get('type', 'unknown')}", status))
        if profile.get("source_id"):
            info.append(f"Native source: {profile['source_id']}")
        if profile.get("xkb_file"):
            section("ORIGINAL XKB FILE")
            file_content(profile["xkb_file"])
        if sid:
            section("PUBLISHED USER XKB FILE (including generated shortcut groups)")
            try:
                path = user_xkb.user_root() / "symbols" / sid
                data = user_xkb.read_file(path)
                if data is None:
                    raise ValueError("Publication missing")
                symbols = data.decode("utf-8")
                info.extend((str(path), symbols))
                plan = manual_shortcuts.read_publication_plan(symbols)
                if plan:
                    section("PUBLISHED SHORTCUT PLAN")
                    info.append(json.dumps(plan, ensure_ascii=False, indent=2))
                    token = user_xkb.shortcut_token(profile)
                    if wayland and profile is active:
                        loaded = gnome_wayland.shortcut_token(sid)
                        info.append("GNOME shortcut plan: " + (
                            "Loaded; matches saved configuration" if token and loaded == token
                            else "Not confirmed (or out of date)"))
            except (user_xkb.PublicationError, OSError, ValueError, UnicodeError) as exc:
                info.append(f"Cannot verify publication/shortcut plan: {exc}")
        section("SAVED UOK SHORTCUTS")
        info.append(json.dumps(profile.get("shortcuts", {}), ensure_ascii=False, indent=2)
                    if profile.get("shortcuts") else "No saved native UOK shortcut rules.")
        if profile.get("shortcut_drafts"):
            section("SHORTCUT DRAFTS (local simulation only)")
            info.append(json.dumps(profile["shortcut_drafts"], ensure_ascii=False, indent=2))
    return "\n".join(info).lstrip() + "\n"


def mostrar_configuracion_completa(_):
    """Open one read-only keyboard window; keep the CLI report separate."""
    try:
        editor = (Path(_APP.__file__).resolve().with_name("uok-layout-editor.py") if _APP
                  else Path(__file__).resolve().parent.parent / "uok-layout-editor.py")
        if not editor.is_file():
            raise ValueError("Visual editor not installed")
        subprocess.Popen([sys.executable, str(editor), "--view-current"], start_new_session=True)
    except (OSError, ValueError) as exc:
        notify("Keyboard", str(exc))


def abrir_editor_visual(_item=None):
    import sys
    candidates = [Path(__file__).resolve().parent / "uok-layout-editor.py",HOME / ".local" / "bin" / "uok-layout-editor.py",
        Path.cwd() / "uok-layout-editor.py"]
    editor = next((path for path in candidates if path.exists()), None)
    if editor is None:
        notify("UrOwnKeyboard", "No se encontró el editor visual.")
        return
    proc = subprocess.Popen([sys.executable, str(editor)],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
    try:
        import threading
        def _wait_and_refresh():
            try:
                proc.wait()
            except Exception:
                return
            try:
                _restart_indicator()
            except Exception:
                pass
        threading.Thread(target=_wait_and_refresh, daemon=True).start()
    except Exception:
        pass

_PROFILE_FUNCTIONS = ['load_profiles', 'crear_layout_visual', 'importar_configuracion', 'borrar_si_seguro', 'uok_profile_is_current',
    'uok_safe_before_delete_profile', 'eliminar_configuracion', 'get_current_profile', 'get_xkb_spec_actual', 'mostrar_distribucion_actual',
    'mostrar_texto', 'mostrar_configuracion_completa', 'abrir_editor_visual']

def _bind_app_globals(app):
    module_globals = globals()
    for name, value in app.__dict__.items():
        if not name.startswith("__"):
            module_globals[name] = value
    # Mantener el comportamiento anterior del exec(..., app.__dict__):
    # las funciones veían el __file__ de teclado-indicador.py.
    module_globals["__file__"] = app.__dict__.get("__file__", __file__)

def install(app):
    global _APP
    _APP = app
    _bind_app_globals(app)
    for name in _PROFILE_FUNCTIONS:
        setattr(app, name, globals()[name])