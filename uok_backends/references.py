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


def source(ref):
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
    with Keymap(source(ref).encode()) as km:
        return {key: km.sample(key, state, logical_lock=True) for key in supported_positions()}


@lru_cache(maxsize=64)
def missing_positions(ref):
    """Positions absent in every ordinary modifier state of the reference.

    A deliberate NoSymbol at an individual level is not a missing key.
    AltGr never activates our external shortcut groups.
    """
    from .shortcut_layers import STATES
    from .physical_keys import supported_positions
    missing = set(supported_positions())
    for state in STATES:
        if state[-1]:
            continue
        missing.intersection_update(key for key, sample in samples(ref, state).items()
                                    if sample[0] == "NoSymbol")
        if not missing:
            break
    return frozenset(missing)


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


def audit_states(refs=None):
    """Probe all 64 modifier states, plus each Num Lock state on keypad keys.

    A successful probe is not proof that the reference can be published:
    compilation of generated groups and live activation are separate checks.
    """
    from .shortcut_layers import Keymap, STATES
    from .physical_keys import supported_positions
    positions = sorted(supported_positions())
    keypad = ("KP0", "KP1", "KP2", "KP3", "KP4", "KP5", "KP6", "KP7",
              "KP8", "KP9", "KPDL", "KPAD", "KPSU", "KPMU", "KPDV", "KPEN")
    result = {}
    for ref in catalogue() if refs is None else refs:
        if ref == "original":
            continue
        context = "compilation"
        try:
            with Keymap(source(ref).encode()) as km:
                for state in STATES:
                    for key in positions:
                        context = f"{key}, state={state}"
                        km.sample(key, state, logical_lock=True)
                    for key in keypad:
                        for num in (False, True):
                            context = f"{key}, state={state}, NumLock={num}"
                            km.sample(key, state, logical_lock=True, numlock=num)
        except (KeyError, OSError, ValueError) as exc:
            result[ref] = f"{context}: {exc}"
        else:
            result[ref] = None
    return result


@lru_cache(maxsize=32)
def nonstandard_caps(ref):
    from .shortcut_layers import Keymap
    with Keymap(source(ref).encode()) as km:
        return km.sample("CAPS", (False,) * 6)[0] != "Caps_Lock"


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Inspect local XKB reference maps")
    parser.add_argument("--all-states", action="store_true", help="Probe modifier and keypad states")
    parser.add_argument("--reference", action="append", choices=sorted(set(catalogue()) - {"original"}),
                        help="Restrict the full-state audit to a reference (repeatable)")
    args = parser.parse_args()
    if args.reference and not args.all_states:
        parser.error("--reference requires --all-states")
    results = audit_states(args.reference) if args.all_states else audit_levels()
    failures = {ref: reason for ref, reason in results.items() if reason is not None}
    label = "Modifier and keypad states" if args.all_states else "Normal/Shift"
    print(f"{label}: {len(results) - len(failures)}/{len(results)} available references")
    for ref, reason in failures.items():
        print(f"  {ref}: {reason}")
    print("This audit does not certify publication or global shortcuts.")
    raise SystemExit(bool(failures))
