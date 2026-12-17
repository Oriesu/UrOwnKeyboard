"""Common profile shortcut service. No desktop or privileged configuration writes."""
import json
from pathlib import Path

from . import gnome_wayland as bridge, manual_shortcuts, profile_removal, shortcut_model as model, user_xkb, physical_keys
from . import system_xkb_install as system
from .session import is_gnome_wayland

# Compatibility exports: all derive from the shared installed XKB model.
PHYSICAL = physical_keys.aliases()
ROWS = tuple(tuple(physical_keys.label(name) for name in row)
             for row in physical_keys.rows(physical_keys.supported_positions()))
DISPLAY = physical_keys.DISPLAY
HARDWARE = {code: physical_keys.label(name) for code, name in physical_keys.evdev_keycodes().items()
            if name in physical_keys.supported_positions()}


def ordinary(profile):
    user_xkb.source_id(profile)
    if (profile.get("id") in (*user_xkb.PROBE_MARKERS, "state_probe") or
            profile.get("state_probe") or profile.get("shortcut_probe")):
        raise ValueError("Choose a normal UOK profile, not an experimental probe")


def config(profile):
    ordinary(profile)
    return model.normalize(profile.get("shortcuts", {"version": 1, "reference": "original", "bindings": []}))


def combination(value, physical=False):
    parts = value.split("+")
    if len(parts) < 2:
        raise ValueError("Use a combination such as Ctrl+H")
    mods = model.modifiers([part.lower() for part in parts[:-1]])
    key = parts[-1]
    if physical:
        key = PHYSICAL.get(key.upper(), key.upper())
        if key not in (physical_keys.supported_positions() | manual_shortcuts.KEYPAD_TRIGGERS):
            raise ValueError("Unknown physical key: " + parts[-1])
    else:
        key = manual_shortcuts.target_key(key)
    return {"key": key, "modifiers": mods}


def bind(data, source, target, with_shift=False):
    data = model.normalize(data)
    trigger = combination(source, physical=True)
    action = {"type": "remap", **combination(target)}
    pairs = [(trigger, action)]
    if with_shift:
        if "shift" in trigger["modifiers"] or "shift" in action["modifiers"]:
            raise ValueError("--with-shift requires combinations without Shift")
        pairs.append(tuple(dict(item, modifiers=model.modifiers(item["modifiers"] + ["shift"]))
                           for item in (trigger, action)))
    for trigger, action in pairs:
        data["bindings"] = [entry for entry in data["bindings"] if entry["trigger"] != trigger]
        data["bindings"].append({"trigger": trigger, "action": action})
    return model.normalize(data)


def remove(data, source, with_shift=False):
    data = model.normalize(data)
    trigger = combination(source, physical=True)
    targets = [trigger]
    if with_shift:
        if "shift" in trigger["modifiers"]:
            raise ValueError("--with-shift requires a combination without Shift")
        targets.append(dict(trigger, modifiers=model.modifiers(trigger["modifiers"] + ["shift"])))
    before = len(data["bindings"])
    data["bindings"] = [entry for entry in data["bindings"] if entry["trigger"] not in targets]
    if before == len(data["bindings"]):
        raise ValueError("No matching manual shortcut")
    return data


def _local_path(profile, profiles_dir):
    directory = Path(profiles_dir)
    path = directory / (profile["id"] + ".json")
    if (directory.resolve() != directory or path.is_symlink() or
            Path(profile.get("_profile_file", "")) != path):
        raise ValueError("Profile is not a normal owned local file")
    return path


def save(profile, data, profiles_dir, *, drafts=None):
    """Update an ordinary local profile and its existing owned publication.

    Validate all groups first. If the published source is active, switch to
    a configured fallback. Preserve the source list and original symbols.
    On an ordinary publish failure the profile JSON is restored.
    Return whether a configured source needs a refreshed Shell plan.
    """
    ordinary(profile)
    path = _local_path(profile, profiles_dir)
    raw = user_xkb.read_file(path)
    old = {key: value for key, value in profile.items() if key != "_profile_file"}
    if raw is None or json.loads(raw) != old:
        raise ValueError("Profile changed; reopen it and retry")
    updated = dict(old)
    if data is None:
        updated.pop("shortcuts", None)
    else:
        updated["shortcuts"] = model.normalize(data)
    if drafts is not None:
        if drafts:
            updated["shortcut_drafts"] = drafts
        else:
            updated.pop("shortcut_drafts", None)
    if updated == old:
        return False

    if updated.get("shortcuts") == old.get("shortcuts"):
        user_xkb.atomic_write(path, (json.dumps(updated, indent=2, ensure_ascii=False) + "\n").encode())
        return False

    # Compile before any local or native changes, even for an unpublished profile.
    if "shortcuts" in updated:
        user_xkb.publication_data(updated)
    sid = user_xkb.source_id(profile)
    published = user_xkb.published_source_id(profile)
    if published is None and user_xkb.publication_exists(profile):
        raise user_xkb.PublicationError("Incomplete publication; nothing changed")

    configured = False
    if published:
        sources = system.strict_gnome_sources()
        if sources is None:
            raise user_xkb.PublicationError("Cannot verify configured input sources")
        configured = any(profile_removal._matches(item, sid) for item in sources)
        if configured:
            if not is_gnome_wayland() or not bridge.shortcuts_available():
                raise user_xkb.PublicationError("Update UOK and start a supported GNOME Wayland session before editing this published profile")
            current = bridge.current_source()
            if current not in sources:
                raise user_xkb.PublicationError("Cannot verify active source; nothing changed")
            if profile_removal._matches(current, sid):
                fallback = next((item for item in sources if item[0] == "xkb" and
                                 not item[1].startswith("uok_") and
                                 not profile_removal._matches(item, sid)), None)
                if fallback is None or not bridge.activate_source(*fallback).ok:
                    raise user_xkb.PublicationError("Cannot select another keyboard safely; nothing changed")
            current = bridge.current_source()
            if (system.strict_gnome_sources() != sources or current not in sources or
                    profile_removal._matches(current, sid)):
                raise user_xkb.PublicationError("Input source changed concurrently; retry")

    # If publishing fails, its own transaction restores the XKB files, and
    # the previous profile is put back. A crash is caught by token checking.
    if user_xkb.read_file(path) != raw:
        raise ValueError("Profile changed concurrently; retry")
    saved = (json.dumps(updated, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    user_xkb.atomic_write(path, saved)
    try:
        if published:
            user_xkb.publish(updated)
    except Exception:
        if user_xkb.read_file(path) == saved:
            user_xkb.atomic_write(path, raw)
        raise
    if user_xkb.read_file(path) != saved:
        raise user_xkb.PublicationError("Profile changed during publication; reopen it and update before activating")
    if configured:
        if "shortcuts" in updated:
            token = user_xkb.shortcut_token(updated)
            if not token or not bridge.confirm_shortcut_plan(sid, token).ok:
                raise user_xkb.PublicationError("Shortcuts saved and published, but GNOME did not confirm the new plan. Restart your session before activating the profile.")
        elif not bridge.reload_shortcuts() or bridge.shortcut_token(sid) != "":
            raise user_xkb.PublicationError("Shortcuts removed and published; restart your session to refresh GNOME.")
    return configured
