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
