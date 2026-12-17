"""Read-only inventory and explicitly requested recovery of user XKB orphans."""
import json
from pathlib import Path

from . import gnome_wayland, user_xkb
from . import system_xkb_install as system
from .session import is_gnome_wayland


def _records(directory):
    """Unlike the display inventory, never silently ignore a broken record."""
    directory = Path(directory)
    if directory.resolve() != directory:
        raise user_xkb.PublicationError("Redirected profile directory")
    records, errors = {}, []
    for path in sorted(directory.glob("*.json")):
        try:
            profile = json.loads(user_xkb.read_file(path))
            if not isinstance(profile, dict):
                raise ValueError("Not a profile object")
            sid = user_xkb.source_id(profile)
            records.setdefault(sid, []).append(profile)
        except (OSError, ValueError, TypeError, user_xkb.PublicationError) as exc:
            errors.append((path.name, "invalid-record", str(exc)))
    return records, errors


def _registry():
    root = user_xkb.user_root()
    if any((root / name).is_symlink() for name in ("rules", "symbols", "types")):
        raise user_xkb.PublicationError("Redirected user XKB directory")
    entries, _ = user_xkb.read_registry(root / "rules/evdev.xml")
    return root, entries


def _configured(sources, sid):
    return any(kind == "xkb" and value.split("+", 1)[0] == sid
               for kind, value in sources)


def audit(directory, sources=None):
    """Report states with positive ownership evidence; never erase anything."""
    rows = []
    try:
        records, errors = _records(directory)
        rows.extend(errors)
        root, entries = _registry()
    except (OSError, user_xkb.PublicationError) as exc:
        return rows + [("registry", "unknown", str(exc))]
    if sources is None:
        rows.append(("native", "unknown", "Configured sources could not be verified"))
    for sid in sorted(records.keys() | entries.keys()):
        profiles = records.get(sid, [])
        configured = sources is not None and _configured(sources, sid)
        if len(profiles) > 1:
            rows.append((sid, "duplicate-record", "Multiple records claim this source"))
            continue
        if profiles:
            original = profiles[0].get("xkb_file")
            if not isinstance(original, str) or not original or not Path(original).is_file():
                rows.append((sid, "missing-original", "Restore the original profile symbols"))
        if sid not in entries:
            rows.append((sid, "unverified-source" if configured else "local-only",
                         "No verified publication; use publish with the local profile"))
            continue
        try:
            user_xkb._check_owned(entries, sid, root / "symbols" / sid)
            if len(entries[sid]) == 3 or sid in (user_xkb.CTRL_SID, user_xkb.LAYER_SID):
                user_xkb._verify_shared(root, entries)
        except (OSError, user_xkb.PublicationError) as exc:
            rows.append((sid, "damaged-publication", str(exc)))
            continue
        if not profiles:
            state = "orphan-configured" if configured else "orphan"
            if sources is None or errors:
                state = "possible-orphan"
            rows.append((sid, state, "Verified publication has no matching readable profile"))
        else:
            rows.append((sid, "configured" if configured else "published",
                         "Native source state unknown" if sources is None else "Publication intact"))
    # Files left by an interrupted write may lack registry metadata. A name
    # alone cannot establish ownership, even if it matches a local profile.
    for folder in ("symbols", "types"):
        for path in sorted((root / folder).glob("uok_*")):
            if path.name not in entries:
                rows.append((path.name, "unregistered-file", folder + ": ownership unknown; preserved"))
    # A name alone is not evidence of ownership. Never offer these for removal.
    if sources is not None:
        for sid in sorted({value.split("+", 1)[0] for kind, value in sources
                           if kind == "xkb" and value.startswith("uok_")} - records.keys() - entries.keys()):
            rows.append((sid, "unverified-source", "No UOK ownership evidence; preserved"))
    return rows


def unpublish_orphan(directory, sid):
    """Remove only an intact, detached ordinary user publication, by exact ID."""
    if not is_gnome_wayland():
        raise user_xkb.PublicationError("Orphan removal requires a verified GNOME Wayland session")
    profile = {"id": sid.removeprefix("uok_")}
    if sid != user_xkb.source_id(profile) or profile["id"] in user_xkb.PROBE_MARKERS:
        raise user_xkb.PublicationError("Specify the exact ordinary published source ID (uok_…)")

    def verify():
        records, errors = _records(directory)
        if errors or sid in records:
            raise user_xkb.PublicationError("Profile inventory is incomplete or this source has a profile; preserved")
        sources = system.strict_gnome_sources()
        current = gnome_wayland.current_source()
        if (not sources or current not in sources or current[0] != "xkb"
                or _configured(sources, sid) or gnome_wayland.has_input_source("xkb", sid) is not False):
            raise user_xkb.PublicationError("Source still configured, normal writing inactive or native state unknown; remove it in GNOME Settings first")
        return sources

    sources = verify()
    _, entries = _registry()
    if sid not in entries:
        raise user_xkb.PublicationError("No verified UOK registry entry; preserved")

    def guard(current_entries):
        if current_entries.get(sid) != entries[sid] or verify() != sources:
            raise user_xkb.PublicationError("Publication or source list changed; rerun the diagnostic")

    return user_xkb.unpublish(profile, sources, guard=guard)


def repair_publication(directory, sid):
    """Repair a detached publication without activating or rewriting its profile."""
    if not is_gnome_wayland():
        raise user_xkb.PublicationError("Recovery requires a verified GNOME Wayland session")
    identity = {"id": sid.removeprefix("uok_")}
    if sid != user_xkb.source_id(identity) or identity["id"] in user_xkb.PROBE_MARKERS:
        raise user_xkb.PublicationError("Specify the exact ordinary published source ID (uok_…)")

    def verify():
        records, errors = _records(directory)
        if errors or len(records.get(sid, [])) != 1:
            raise user_xkb.PublicationError("Expected exactly one readable local profile; preserved")
        sources = system.strict_gnome_sources()
        current = gnome_wayland.current_source()
        if (not sources or current not in sources or current[0] != "xkb"
                or _configured(sources, sid) or gnome_wayland.has_input_source("xkb", sid) is not False):
            raise user_xkb.PublicationError("Source still configured, normal writing inactive or native state unknown; remove it in GNOME Settings first")
        profile = records[sid][0]
        if not isinstance(profile.get("xkb_file"), str) or not Path(profile["xkb_file"]).is_file():
            raise user_xkb.PublicationError("Original symbols missing; preserved")
        original = Path(profile["xkb_file"])
        if original.resolve() != original:
            raise user_xkb.PublicationError("Original symbols path is redirected; preserved")
        return profile, sources, user_xkb.read_file(original)

    profile, sources, original = verify()
    _, entries = _registry()
    if sid not in entries:
        raise user_xkb.PublicationError("No verified UOK registry entry; preserved")

    def guard(current_entries):
        if current_entries.get(sid) != entries[sid] or verify() != (profile, sources, original):
            raise user_xkb.PublicationError("Profile, publication or native source list changed; rerun the diagnostic")

    try:
        return user_xkb.repair(profile, guard=guard)
    except (ValueError, KeyError, TypeError) as exc:
        raise user_xkb.PublicationError(f"Invalid original profile; preserved: {exc}") from exc
