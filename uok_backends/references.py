"""Selectable references from the installed XKB catalogue, never from profile text."""
from functools import lru_cache
import re
from pathlib import Path
import xml.etree.ElementTree as ET

BUILTINS = {"original": ("Original", "", ""),
            "qwerty": ("QWERTY · Internacional", "us", "altgr-intl"),
            "qwertz": ("QWERTZ · Alemania", "de", ""),
            "azerty": ("AZERTY · Francia", "fr", "")}
LOCAL = {"es": "Español", "de": "Alemán", "us": "Inglés estadounidense",
         "gb": "Inglés británico", "fr": "Francés", "pt": "Portugués",
         "it": "Italiano", "latam": "Español latinoamericano", "br": "Portugués de Brasil"}


@lru_cache(maxsize=1)
def catalogue():
    result = dict(BUILTINS)
    try:
        layouts = ET.parse(Path("/usr/share/X11/xkb/rules/evdev.xml")).findall("./layoutList/layout")
    except (OSError, ET.ParseError):
        return result
    for layout in layouts:
        name = layout.findtext("configItem/name", "")
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", name) or name.startswith("uok_"):
            continue
        for item in [layout] + layout.findall("variantList/variant"):
            variant = "" if item is layout else item.findtext("configItem/name", "")
            if variant and not re.fullmatch(r"[a-zA-Z0-9_-]+", variant):
                continue
            key = name + ("+" + variant if variant else "")
            label = item.findtext("configItem/description") or key
            if name in LOCAL:
                label = LOCAL[name] + (" · " + label if variant else "")
            result.setdefault(key, (label, name, variant))
    return result


def include(ref):
    _, layout, variant = catalogue()[ref]
    if not layout:
        raise ValueError("La distribución original no tiene referencia externa")
    return layout + ("(" + variant + ")" if variant else "")


def _source(ref):
    return ('xkb_keymap { xkb_keycodes { include "evdev+aliases(qwerty)" }; '
            'xkb_types { include "complete" }; xkb_compatibility { include "complete" }; '
            'xkb_symbols { include "pc+' + include(ref) + '+inet(evdev)" }; };')


@lru_cache(maxsize=256)
def samples(ref, state):
    """Use the original session's logical Lock, not a reference's CAPS key.

    Colemak and Neo can give that *physical* key a different purpose. A
    reference changes the shortcut symbols, not the physical modifier map.
    """
    from .shortcut_layers import Keymap
    from .physical_keys import supported_positions
    with Keymap(_source(ref).encode()) as km:
        return {key: km.sample(key, state, logical_lock=True) for key in supported_positions()}


@lru_cache(maxsize=32)
def letters(ref, shifted):
    from .profile_shortcuts import PHYSICAL
    values = samples(ref, (shifted, False, False, False, False, False))
    return {label: values[key][0] for label, key in PHYSICAL.items()}


def audit_levels():
    """Inspect Normal and Shift for all installed catalog entries.

    This is not a publication or compatibility certification: variants can
    still change modifier topology, require an IME, or fail group validation.
    """
    result = {}
    for ref in catalogue():
        if ref == "original":
            continue
        try:
            letters(ref, False)
            letters(ref, True)
        except (OSError, ValueError) as exc:
            result[ref] = str(exc)
        else:
            result[ref] = None
    return result


if __name__ == "__main__":
    results = audit_levels()
    failures = {ref: reason for ref, reason in results.items() if reason is not None}
    print(f"Normal/Shift: {len(results) - len(failures)}/{len(results)} available references")
    for ref, reason in failures.items():
        print(f"  {ref}: {reason}")
    print("This audit does not certify publication or global shortcuts.")

@lru_cache(maxsize=32)
def nonstandard_caps(ref):
    from .shortcut_layers import Keymap
    with Keymap(_source(ref).encode()) as km:
        return km.sample("CAPS", (False,) * 6)[0] != "Caps_Lock"
