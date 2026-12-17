import ast
import os
import re
import shlex
import subprocess
from pathlib import Path

from .result import ActivationResult
from .profile_store import safe_id

GNOME_SCHEMA = "org.gnome.desktop.input-sources"
GNOME_KEY = "sources"
SYSTEM_SYMBOLS_DIR = Path("/usr/share/X11/xkb/symbols")
EVDEV_XML = Path("/usr/share/X11/xkb/rules/evdev.xml")


def run(cmd, **kwargs):
    return subprocess.run([str(x) for x in cmd], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, **kwargs)


def profile_system_xkb_id(profile):
    """Return one technical identifier, without guessing historical aliases."""
    profile_id = (profile or {}).get("id") or (profile or {}).get("name") or "profile"
    return safe_id(str(profile_id))


def profile_system_xkb_ids(profile):
    """Exact identifiers only: the current ID and any explicitly recorded ID."""
    if not profile:
        return []
    return sorted({str(value) for value in
                   (profile.get("id"), profile.get("system_xkb_id")) if value})


def system_layout_file(system_id):
    return SYSTEM_SYMBOLS_DIR / system_id


def strict_gnome_sources():
    try:
        result = run(["gsettings", "get", GNOME_SCHEMA, GNOME_KEY])
        if result.returncode != 0:
            return None
        raw = (result.stdout or "").strip()
        if raw.startswith("@a(ss) "):
            raw = raw[len("@a(ss) "):]
        value = ast.literal_eval(raw)
        if not isinstance(value, list) or any(
            not isinstance(item, tuple) or len(item) != 2
            or not all(isinstance(part, str) and part for part in item)
            for item in value
        ):
            return None
        return value
    except (OSError, ValueError, SyntaxError):
        return None


def gnome_sources():
    return strict_gnome_sources() or []


def _sources_literal(sources):
    return "[" + ", ".join(f"({source_type!r}, {source_id!r})" for source_type, source_id in sources) + "]"


def ensure_gnome_source(source_id):
    sources = strict_gnome_sources()
    if sources is None:
        return ActivationResult.fail("No se pudo consultar la lista de fuentes GNOME.")
    target = ("xkb", source_id)
    if target not in sources:
        sources.append(target)
        value = _sources_literal(sources)
        result = run(["gsettings", "set", GNOME_SCHEMA, GNOME_KEY, value])
        if result.returncode != 0:
            return ActivationResult.fail("No se pudo añadir la fuente a GNOME.", result.stderr or result.stdout)
    return ActivationResult.ok_result("Fuente GNOME disponible.")


def activate_gnome_source_id(source_id):
    from . import gnome_wayland
    sources = strict_gnome_sources()
    if sources is None or ("xkb", source_id) not in sources:
        return ActivationResult.fail("La fuente XKB no está añadida en GNOME.", source_id)
    return gnome_wayland.activate_source("xkb", source_id)


def _xml_escape(text):
    return (str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;"))


# System XKB belongs to the distribution. Do not write to it, even when
# /usr/share/X11/xkb is a symlink to a new package-managed root.
# A separately validated external registration backend is required.
SYSTEM_XKB_WRITE_BLOCKED = (
    "Las modificaciones globales de XKB están deshabilitadas mientras se "
    "valida un backend seguro. Se conserva el perfil local."
)


def system_xkb_root():
    try:
        return SYSTEM_SYMBOLS_DIR.parent.resolve()
    except (OSError, RuntimeError):
        return "unknown (unable to resolve XKB root)"


def install_profile_as_system_layout(profile):
    if not profile:
        return ActivationResult.fail("Perfil vacío.")
    system_id = profile_system_xkb_id(profile)
    return ActivationResult.fail(
        SYSTEM_XKB_WRITE_BLOCKED,
        f"Layout: {system_id}; raíz XKB: {system_xkb_root()}",
    )


def ensure_profile_available_in_gnome(profile):
    install = install_profile_as_system_layout(profile)
    if not install.ok:
        return install
    system_id = install.message
    added = ensure_gnome_source(system_id)
    if not added.ok:
        return added
    return ActivationResult.ok_result(system_id)


def activate_profile_gnome_wayland(profile):
    from . import user_xkb, gnome_wayland, profile_removal
    managed = "shortcuts" in profile and not profile.get("state_probe")
    try:
        if managed and not gnome_wayland.shortcuts_available():
            return ActivationResult.fail("GNOME shortcuts unavailable; update UOK and restart the session.")
        sid = user_xkb.published_source_id(profile)
        ordinary = profile.get("id") not in (*user_xkb.PROBE_MARKERS, "state_probe") and not (
            profile.get("state_probe") or profile.get("shortcut_probe"))
        if managed or ordinary:
            # Explicit profile activation registers its single owned source.
            # Import/publication alone does not change the user's source list.
            sources = strict_gnome_sources()
            if sources is None:
                return ActivationResult.fail("Cannot verify GNOME input sources")
            target = ("xkb", user_xkb.source_id(profile))
            if not sid:
                if any(profile_removal._matches(item, target[1]) for item in sources):
                    return ActivationResult.fail("Unverified input source; nothing changed")
                sid = user_xkb.publish(profile, new=True)
            if sid != target[1]:
                return ActivationResult.fail("Unexpected published source identity")
            token = user_xkb.shortcut_token(profile) if managed else None
            if managed and not token:
                return ActivationResult.fail("Cannot verify published shortcuts")
            if target not in sources:
                if any(profile_removal._matches(item, sid) for item in sources):
                    return ActivationResult.fail("Conflicting configured variant; nothing changed")
                if not managed and gnome_wayland.current_source() not in sources:
                    return ActivationResult.fail("Cannot verify active GNOME source; source list unchanged")
                profile_removal._write_sources(sources, sources + [target])
            if managed:
                ready = gnome_wayland.confirm_shortcut_plan(sid, token)
                if not ready.ok:
                    return ready
    except (user_xkb.PublicationError, OSError, ValueError) as exc:
        return ActivationResult.fail("Cannot verify the user XKB publication", str(exc))
    if not sid:
        return ActivationResult.fail("Publish this profile with uok publish, then add it in GNOME Settings.")
    activated = activate_gnome_source_id(sid)
    if not activated.ok:
        return activated
    return ActivationResult.ok_result(sid)


def remove_system_layouts(system_ids):
    """Read-only preflight: refuse removal while any global resource exists."""
    ids = {str(value).strip() for value in (system_ids or []) if value}
    if not ids:
        return ActivationResult.ok_result("Sin layout de sistema.")
    if any(not re.fullmatch(r"[A-Za-z0-9_.-]+", value) or value in {".", ".."} for value in ids):
        return ActivationResult.fail("Identificador XKB inválido.")
    try:
        text = EVDEV_XML.read_text(encoding="utf-8")
        plain_path = EVDEV_XML.with_name("evdev")
        plain = plain_path.read_text(encoding="utf-8") if plain_path.exists() else ""
        if not SYSTEM_SYMBOLS_DIR.is_dir():
            raise OSError("No se puede consultar el directorio de símbolos XKB")
        for system_id in sorted(ids):
            path = system_layout_file(system_id)
            if (path.exists() or path.is_symlink()
                or f"<name>{system_id}</name>" in text
                or f"<!-- UOK layout: {system_id} -->" in text
                or re.search(r"^\s*" + re.escape(system_id) + r"\s*=\s*" + re.escape(system_id) + r"\s*$", plain, re.M)):
                return ActivationResult.fail(SYSTEM_XKB_WRITE_BLOCKED, f"Recurso global: {system_id}")
    except (OSError, UnicodeError) as exc:
        return ActivationResult.fail("No se pudo verificar el registro XKB.", str(exc))
    return ActivationResult.ok_result("No hay recursos globales asociados.")


def remove_profile_system_layout(profile):
    ids = profile_system_xkb_ids(profile)
    if not ids:
        return ActivationResult.ok_result("Sin layout de sistema.")
    # Reserved shortcut probes were created exclusively for user-XKB.
    # A same-named package/system symbol is not their publication. Never
    # touch that resource, and do not infer legacy ownership from its name.
    from . import user_xkb
    local_probe = (
        profile.get("type") == "imported-profile"
        and not profile.get("wayland_ready")
        and not profile.get("system_xkb_id")
        and profile.get("id") in user_xkb.PROBE_MARKERS
        and profile.get("shortcut_probe") == user_xkb.PROBE_MARKERS[profile["id"]]
    )
    if local_probe:
        try:
            if user_xkb.publication_exists(profile):
                return ActivationResult.fail("Unpublish the user XKB layout before deleting this profile.")
            text = EVDEV_XML.read_text(encoding="utf-8")
            if re.search(r"<!--\s*UOK layout:\s*" + re.escape(profile["id"]) + r"\s*-->", text):
                return ActivationResult.fail(SYSTEM_XKB_WRITE_BLOCKED,
                                             "Registro global marcado por UOK: " + profile["id"])
            ids = sorted(set(ids) | {user_xkb.source_id(profile)})
        except (user_xkb.PublicationError, OSError, UnicodeError) as exc:
            return ActivationResult.fail("No se pudo verificar el registro XKB.", str(exc))
    else:
        result = remove_system_layouts(ids)
        if not result.ok:
            return result
    # The canonical user publication ID is not a historical alias. A
    # dangling reference must not survive deletion of its local profile.
    try:
        ids = sorted(set(ids) | {user_xkb.source_id(profile)})
    except user_xkb.PublicationError as exc:
        return ActivationResult.fail("Identificador XKB inválido.", str(exc))
    sources = strict_gnome_sources()
    if sources is None:
        return ActivationResult.fail("No se pudo consultar la lista de fuentes GNOME.")
    if any(kind == "xkb" and (sid == system_id or sid.startswith(system_id + "+"))
           for kind, sid in sources for system_id in ids):
        return ActivationResult.fail(
            SYSTEM_XKB_WRITE_BLOCKED,
            "Existe una referencia GNOME; se conserva el perfil para no dejar referencias rotas.",
        )
    return ActivationResult.ok_result("No hay referencias GNOME/XKB asociadas.")
