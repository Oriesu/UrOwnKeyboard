"""Shared, conservative removal of verified user publications."""
from . import gnome_wayland, user_xkb
from . import system_xkb_install as system
from .session import is_gnome_wayland


def _matches(source, sid):
    kind, value = source
    return kind == "xkb" and (value == sid or value.startswith(sid + "+"))


def _write_sources(expected, desired):
    if system.strict_gnome_sources() != expected:
        raise user_xkb.PublicationError("GNOME sources changed concurrently; retry")
    result = system.run(["gsettings", "set", system.GNOME_SCHEMA,
                         system.GNOME_KEY, system._sources_literal(desired)])
    if result.returncode or system.strict_gnome_sources() != desired:
        raise user_xkb.PublicationError("GNOME did not confirm the requested source list")


def unpublish_owned(profile):
    """Detach only a verified UOK publication; preserve the local profile."""
    sid = user_xkb.published_source_id(profile)
    if sid is None:
        if user_xkb.publication_exists(profile):
            raise user_xkb.PublicationError("Publication incomplete or ownership unknown; preserved")
        return user_xkb.source_id(profile)
    before = system.strict_gnome_sources()
    if before is None:
        raise user_xkb.PublicationError("GNOME sources unknown; publication preserved")
    after = [item for item in before if not _matches(item, sid)]
    changed = before != after
    if changed:
        if not after:
            raise user_xkb.PublicationError("Add another GNOME input source before deleting the last one")
        if not is_gnome_wayland():
            raise user_xkb.PublicationError("Automatic source detachment is currently supported only in GNOME Wayland")
        current = gnome_wayland.current_source()
        if current not in before:
            raise user_xkb.PublicationError("Cannot verify the active GNOME source; publication preserved")
        if _matches(current, sid):
            # Prefer a configured native XKB source, never invent a fallback.
            fallback = next((item for item in after if item[0] == "xkb"), after[0])
            result = gnome_wayland.activate_source(*fallback)
            if not result.ok:
                raise user_xkb.PublicationError("Cannot activate fallback: " + result.message)
        _write_sources(before, after)
    try:
        # Re-read after the change; the low-level operation retains its own guard.
        return user_xkb.unpublish(profile, system.strict_gnome_sources())
    except (user_xkb.PublicationError, OSError) as exc:
        if changed:
            try:
                if user_xkb.published_source_id(profile) == sid:
                    _write_sources(after, before)
            except (user_xkb.PublicationError, OSError) as rollback:
                raise user_xkb.PublicationError(
                    f"{exc}; source rollback failed: {rollback}; local profile preserved") from exc
        raise


def prepare_delete(profile):
    """Remove a publication before callers delete local files.

    Existing global registrations are deliberately not mutated here.
    """
    if user_xkb.publication_exists(profile):
        unpublish_owned(profile)
    # Do not silently delete a profile whose published ID still has a native
    # reference, even if its registry was lost.
    if is_gnome_wayland():
        sources = system.strict_gnome_sources()
        if sources is None:
            raise user_xkb.PublicationError("GNOME sources unknown; local profile preserved")
        if any(_matches(item, user_xkb.source_id(profile)) for item in sources):
            raise user_xkb.PublicationError("Unverified GNOME source remains; local profile preserved")


def remove_local_profile(profile, profiles_dir, *symbols_dirs):
    """Remove only the matching local record and its own symbols.

    Do not report a successful deletion if the inventory entry survives.
    A foreign or shared symbols file must never be removed.
    """
    import json
    from pathlib import Path
    from .profile_store import load_profiles

    path = Path(profile.get("_profile_file", ""))
    root = Path(profiles_dir).resolve()
    if path.is_symlink() or path.parent.resolve() != root or path.suffix != ".json":
        raise user_xkb.PublicationError("Unsafe local profile record; preserved")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise user_xkb.PublicationError("Cannot verify local profile record: " + str(exc)) from exc
    if record != {key: value for key, value in profile.items() if key != "_profile_file"}:
        raise user_xkb.PublicationError("Local profile changed; reload and retry")
    symbols = Path(profile.get("xkb_file") or "")
    owned = (symbols.name == profile["id"] and not symbols.is_symlink() and
             symbols.parent.resolve() in {Path(directory).resolve() for directory in symbols_dirs})
    others = [p for p in load_profiles(root) if Path(p["_profile_file"]) != path]
    if owned and not any(p.get("xkb_file") and Path(p["xkb_file"]).resolve() == symbols.resolve()
                         for p in others):
        symbols.unlink(missing_ok=True)
    path.unlink()
    if path.exists() or path.is_symlink():
        raise user_xkb.PublicationError("Local profile record remains; deletion incomplete")
