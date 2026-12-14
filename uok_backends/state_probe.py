"""Prepare the isolated state-driven experiment without importing duplicates."""
from pathlib import Path
import json

from . import profile_removal, system_xkb_install as system, user_xkb, manual_shortcuts

PROFILE_ID = "state_probe"
MARKER = "gnome-state-v1"


def prepare(original, profiles_dir, symbols_dir, legacy_symbols_dir, shortcuts=None):
    """Create/resume a dedicated local profile, publish, and append its source.

    A failed publication or registration leaves a recoverable local profile.
    Never overwrite an existing profile, adopt a foreign source, or activate
    the experiment. Source registration follows verified publication.
    """
    base_id = original.get("id")
    user_xkb.source_id(original)
    if base_id == PROFILE_ID or original.get("shortcut_probe") or original.get("state_probe"):
        raise user_xkb.PublicationError("Choose an ordinary original UOK profile")
    data = Path(original["xkb_file"]).read_bytes()
    if not data:
        raise user_xkb.PublicationError("Original symbols are empty")
    profile_path = Path(profiles_dir) / (PROFILE_ID + ".json")
    symbols = Path(symbols_dir) / PROFILE_ID
    legacy = Path(legacy_symbols_dir) / PROFILE_ID
    profile = {
        "type": "imported-profile", "id": PROFILE_ID,
        "name": str(original.get("name") or base_id) + " (State probe)",
        "xkb_file": str(symbols), "state_probe": MARKER,
        "state_probe_base": base_id,
    }
    if shortcuts is not None:
        generated, manifest, config = manual_shortcuts.build(data.decode("utf-8"), shortcuts)
        data = generated.encode("utf-8")
        profile["shortcuts"] = config
        profile["state_probe_plan"] = manifest
    sid = user_xkb.source_id(profile)
    if any(p.is_symlink() for p in (profile_path, symbols, legacy)) or legacy.exists():
        raise user_xkb.PublicationError("State probe path is occupied or redirected")
    before = system.strict_gnome_sources()
    if before is None:
        raise user_xkb.PublicationError("Cannot verify GNOME sources")
    existing = profile_path.exists()
    if existing:
        if json.loads(profile_path.read_text(encoding="utf-8")) != profile:
            raise user_xkb.PublicationError("Existing state_probe has different settings; delete it before recreating")
        if not symbols.is_file() or symbols.read_bytes() != data:
            raise user_xkb.PublicationError("State probe differs from original; delete it before recreating")
    elif symbols.exists() or user_xkb.publication_exists(profile):
        raise user_xkb.PublicationError("Existing state probe resources need review; nothing overwritten")
    published = user_xkb.published_source_id(profile) if existing else None
    if ("xkb", sid) in before and published != sid:
        raise user_xkb.PublicationError("Unverified state probe source exists; nothing changed")

    if not existing:
        user_xkb.validate(user_xkb.user_root(), sid, data)
        with symbols.open("xb") as out:
            try:
                out.write(data)
            except Exception:
                symbols.unlink(missing_ok=True)
                raise
        try:
            with profile_path.open("x", encoding="utf-8") as out:
                try:
                    json.dump(profile, out, indent=2, ensure_ascii=False)
                except Exception:
                    profile_path.unlink(missing_ok=True)
                    raise
        except Exception:
            symbols.unlink(missing_ok=True)
            raise
    # Publish performs its own ownership/compilation checks, including on retry.
    user_xkb.publish(profile)
    if user_xkb.published_source_id(profile) != sid:
        raise user_xkb.PublicationError("Publication could not be verified; local profile retained")
    current = system.strict_gnome_sources()
    if current is None:
        raise user_xkb.PublicationError("GNOME sources unknown; published profile retained")
    target = ("xkb", sid)
    if target not in current:
        profile_removal._write_sources(current, current + [target])
    return sid
