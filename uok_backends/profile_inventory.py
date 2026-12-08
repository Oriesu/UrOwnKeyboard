"""Read-only presentation of configured sources and local profiles."""
from . import user_xkb


def split_sources(sources, profiles):
    """Merge only intact UOK publications configured as exact XKB sources.

    Retain the source index and activation route. Unknown or ambiguous
    ownership must never cause a native source to disappear.
    """
    profiles = list(profiles)
    owners = {}
    for position, profile in enumerate(profiles):
        try:
            sid = user_xkb.published_source_id(profile)
        except (user_xkb.PublicationError, OSError):
            continue
        if sid:
            owners.setdefault(sid, []).append(position)

    rows = []
    merged = set()
    for index, source in enumerate(sources):
        if len(source) != 2:
            continue
        kind, sid = source
        matches = owners.get(sid, []) if kind == "xkb" else []
        if len(matches) == 1:
            position = matches[0]
            if position in merged:
                continue
            merged.add(position)
            rows.append((index, kind, sid, profiles[position]))
        else:
            rows.append((index, kind, sid, None))
    return rows, [profile for i, profile in enumerate(profiles) if i not in merged]

def grouped_sources(sources, profiles):
    """Return external source rows and UOK profile rows in profile order.

    Each UOK row is (profile, source), where source is the original
    (index, kind, id) activation tuple or None if not configured.
    Publication never changes ownership or the profile's section.
    """
    profiles = list(profiles)
    rows, _ = split_sources(sources, profiles)
    external = []
    configured = {}
    for index, kind, sid, profile in rows:
        if profile is None:
            external.append((index, kind, sid))
        else:
            configured[id(profile)] = (index, kind, sid)
    return external, [(profile, configured.get(id(profile))) for profile in profiles]
