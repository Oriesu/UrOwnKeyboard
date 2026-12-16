"""Compile a single layout for display without connecting to an X server."""
import re
import subprocess
import tempfile
from pathlib import Path
from functools import lru_cache
from . import user_xkb

_INCLUDE = re.compile(r"[A-Za-z0-9_-]+(?:\([A-Za-z0-9_-]+\))?")


def compile_layout(include, *, original=None):
    if not isinstance(include, str) or not _INCLUDE.fullmatch(include):
        raise ValueError("Invalid XKB layout identifier")
    # xkbcomp's text output is the resolved keymap, not the active X11 map.
    # Place an explicitly selected profile in a private include root to avoid
    # collisions with system layouts or another profile of the same name.
    with tempfile.TemporaryDirectory(prefix="uok-preview-") as directory:
        root = Path(directory)
        if original is not None:
            (root / "symbols").mkdir()
            (root / "symbols/uok_preview").write_bytes(Path(original).read_bytes())
            include = "uok_preview"
        source = ('xkb_keymap { xkb_keycodes { include "evdev+aliases(qwerty)" }; '
                  'xkb_types { include "complete" }; xkb_compatibility { include "complete" }; '
                  'xkb_symbols { include "pc+' + include + '+inet(evdev)" }; };')
        paths = [root, user_xkb.user_root(), Path.home() / ".xkb"]
        args = ["xkbcomp", "-w", "0", *["-I" + str(p) for p in paths if p.is_dir()],
                "-xkb", "-", "-"]
        result = subprocess.run(args, input=source, text=True, capture_output=True, timeout=10)
        if result.returncode or not result.stdout.strip():
            raise ValueError("Cannot compile XKB layout for preview: " + result.stderr[:1000])
        return result.stdout


def compile_profile(profile, *, published=False):
    if published:
        sid = user_xkb.published_source_id(profile)
        if sid:
            return compile_layout(sid, original=user_xkb.user_root() / "symbols" / sid)
    if not profile.get("xkb_file"):
        raise ValueError("Profile has no XKB symbols file")
    return compile_layout(profile["id"], original=profile["xkb_file"])


def parse_symbols(text):
    """Read resolved Group1 symbols, preserving all XKB levels.

    Do not confuse subsequent action arrays or Group2 with Group1 symbols.
    """
    result = {}
    for code, body in re.findall(r"key\s+<([^>]+)>\s*\{(.*?)\};", text or "", re.S):
        match = re.search(r"symbols\s*\[\s*Group1\s*\]\s*=\s*\[([^\]]*)\]", body)
        if match is None:
            match = re.match(r"\s*\[([^\]]*)\]", body)
        if match:
            values = [value.strip() for value in match.group(1).split(",") if value.strip()]
            if values:
                result[code] = values
    return result


def function_outputs(text, codes, modifiers):
    """Inspect an isolated XKB state, not the live desktop or a key event."""
    return dict(_function_outputs(text, tuple(sorted(codes)), tuple(sorted(modifiers))))


@lru_cache(maxsize=32)
def _function_outputs(text, codes, modifiers):
    if not text:
        return ()
    from .shortcut_layers import Keymap
    mods = set(modifiers)
    state = ("shift" in mods, False, "ctrl" in mods, "alt" in mods,
             "super" in mods, "altgr" in mods)
    result = {}
    try:
        with Keymap(text.encode()) as keymap:
            for code in codes:
                try:
                    result[code] = keymap.sample(code, state)[0]
                except ValueError:
                    continue
    except (OSError, ValueError):
        pass
    return tuple(result.items())


def verify_special_edit(source, code, wanted, original=()):
    """Reject an edit overwritten by inet or one that loses higher levels."""
    with tempfile.TemporaryDirectory(prefix="uok-special-edit-") as directory:
        path = Path(directory) / "probe"
        path.write_text(source, encoding="utf-8")
        actual = parse_symbols(compile_layout("probe", original=path)).get(code, [])
    def levels(values):
        return tuple((list(values) + ["NoSymbol"] * 4)[:4])
    if levels(actual) != levels(wanted):
        raise ValueError(f"<{code}>: XKB no conserva los niveles solicitados ({', '.join(actual) or 'sin símbolo'}).")
    if tuple(actual[4:]) != tuple(original[4:]):
        raise ValueError(f"<{code}>: la edición alteraría niveles especiales superiores a los cuatro editables.")
