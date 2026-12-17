"""Read-only, single-keyboard snapshot of the current composition and shortcuts."""
from dataclasses import dataclass
import json
from pathlib import Path
import subprocess

from . import bindings, gnome_wayland as bridge, ime, layout_preview, profile_store, references, session, user_xkb, x11
from .source_utils import source_id_to_include, include_to_source_id


@dataclass(frozen=True)
class Change:
    kind: str
    trigger: str
    target: str
    status: str


@dataclass(frozen=True)
class Snapshot:
    title: str
    keymap: str | None
    ime: str
    reference: str
    changes: tuple[Change, ...]
    notes: tuple[str, ...]


def shortcut_summary(profile, *, native_confirmed=False):
    """Show explicit deviations, not the automatically inherited reference."""
    if not profile:
        return "Distribución original", (), ()
    try:
        data = bindings.load(profile)
        reference = data["reference"]
        label = references.catalogue().get(reference, (reference,))[0]
        if reference == "original":
            label = "Distribución original"
        drafts = profile.get("shortcut_drafts", {})
        changes = []
        for trigger, target in data["rules"].items():
            if target == bindings.automatic(data, trigger) and trigger not in drafts:
                continue
            sequence, macro = ", " in trigger, ", " in target
            kind = ("Combinación / macro" if sequence and macro else
                    "Combinación" if sequence else "Macro" if macro else "Atajo")
            display = ", ".join(bindings.describe(step) for step in target.split(", "))
            status = ("Solo local" if trigger in drafts else
                      "Configurado y cargado" if native_confirmed else "Configurado · no verificado")
            changes.append(Change(kind, trigger, display, status))
        notes = ()
        if (reference != "original" or any(c.status != "Solo local" for c in changes)) and not native_confirmed:
            notes = ("El mapa de atajos guardado no está confirmado en la sesión.",)
        return label, tuple(changes), notes
    except (ValueError, KeyError, TypeError, OSError, user_xkb.PublicationError) as exc:
        return "No verificable", (), ("No se pudieron leer los atajos: " + str(exc),)


def _own_profile(profiles, sid):
    matches = []
    for profile in profiles:
        try:
            if user_xkb.published_source_id(profile) == sid:
                matches.append(profile)
        except (OSError, ValueError, user_xkb.PublicationError):
            continue
    return matches[0] if len(matches) == 1 else None


def _ime_name(engine):
    if not engine:
        return "Escritura normal"
    try:
        return next((e.label for e in ime.installed_engines() if e.id == engine), engine)
    except ime.IMEError:
        return engine


def current_snapshot(config_dir):
    config_dir = Path(config_dir)
    profiles = profile_store.load_profiles(config_dir / "profiles")
    native = session.is_gnome_wayland()
    profile, sid, keymap = None, None, None
    ime_text, title = "No verificado", "Distribución no identificada"
    notes = []
    if native:
        source = bridge.current_source()
        if source and source[0] == "xkb":
            sid, ime_text = source[1], "Escritura normal"
            actual = ime.current_engine()
            if ime.valid_engine(actual):
                ime_text += " seleccionada; IBus informa: " + actual
        elif source and source[0] == "ibus":
            engine = source[1]
            sid = bridge.ime_layout()
            actual = ime.current_engine()
            ime_text = _ime_name(engine)
            if actual != engine:
                ime_text += " (seleccionado; IBus no confirmado)"
            if not sid:
                notes.append("El puente no confirmó la distribución XKB subyacente del IME.")
        else:
            notes.append("GNOME no confirmó la fuente activa.")
        if sid:
            profile = _own_profile(profiles, sid)
    elif not session.is_wayland():
        # X11 properties can describe a different map than an imported XKB.
        # Show the saved UOK profile only with an explicit verification caveat.
        try:
            saved = json.loads((config_dir / "current-profile.json").read_text())
            if saved.get("type") == "imported-profile":
                profile = next((p for p in profiles if p.get("id") == saved.get("id")), None)
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        try:
            spec = x11.current_spec()
            sid = include_to_source_id(spec) if spec else None
        except (OSError, ValueError):
            pass
        notes.append("X11: la selección guardada o las propiedades XKB no verifican el grupo activo.")
        actual = ime.current_engine()
        if actual and not actual.startswith("xkb:"):
            ime_text = _ime_name(actual) + " (IBus)"
        elif actual:
            ime_text = "Escritura normal"
    else:
        notes.append("Este escritorio Wayland aún no ofrece una comprobación nativa del teclado activo.")

    if profile:
        title = profile.get("name") or profile["id"]
    elif sid:
        title = references.catalogue().get(sid, (sid,))[0]

    try:
        if profile:
            # Preview the exact published base group on GNOME, not the
            # external reference or a guessed IME-specific keyboard.
            keymap = layout_preview.compile_profile(profile, published=native)
        elif sid:
            keymap = layout_preview.compile_layout(source_id_to_include(sid))
    except (OSError, ValueError, subprocess.SubprocessError, user_xkb.PublicationError) as exc:
        notes.append("No se pudo compilar el teclado: " + str(exc))

    confirmed = False
    if profile and sid and native:
        try:
            expected = user_xkb.shortcut_token(profile)
            confirmed = bool(expected and bridge.shortcut_token(sid) == expected)
        except (OSError, ValueError, user_xkb.PublicationError):
            pass
    reference, changes, warnings = shortcut_summary(profile, native_confirmed=confirmed)
    if not keymap and not profile:
        reference = "No verificado"
    notes.extend(warnings)
    return Snapshot(title, keymap, ime_text, reference, changes, tuple(notes))
