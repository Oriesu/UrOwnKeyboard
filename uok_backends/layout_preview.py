"""Compile a single layout for display without connecting to an X server."""
import re
import subprocess
import tempfile
from pathlib import Path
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
