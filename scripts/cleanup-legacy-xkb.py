#!/usr/bin/env python3
"""Explicit one-time removal of marked legacy UOK global XKB registrations.

Normal UOK publication/deletion must never write the system XKB tree.
Run as the desktop user with --apply to request sudo for this migration only.
"""
import argparse
import ast
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET


def plan(root, sid):
    if not re.fullmatch(r"[a-z0-9_]{1,100}", sid):
        raise ValueError("Invalid layout ID")
    registry = root / "rules/evdev.xml"
    symbols = root / "symbols" / sid
    if registry.resolve() != registry or not registry.is_file():
        raise ValueError(f"Missing or redirected registry: {registry}")
    if symbols.parent.resolve() != symbols.parent or not symbols.parent.is_dir():
        raise ValueError(f"Missing or redirected symbols directory: {symbols.parent}")
    if symbols.is_symlink() or symbols.resolve() != symbols:
        raise ValueError(f"Redirected symbols: {symbols}")
    if symbols.exists() and not symbols.is_file():
        raise ValueError(f"Unexpected symbols resource: {symbols}")
    # A missing symbols file is a valid partial-cleanup state. The marked
    # XML block still needs removal; all ownership checks remain in force.
    original = registry.read_bytes()
    text = original.decode("utf-8")
    start = r"<!--\s*UOK layout:\s*" + re.escape(sid) + r"\s*-->"
    end = r"<!--\s*/UOK layout:\s*" + re.escape(sid) + r"\s*-->"
    if len(re.findall(start, text)) != 1 or len(re.findall(end, text)) != 1:
        raise ValueError("Expected exactly one pair of UOK ownership markers")
    pattern = r"(?m)^[ \t]*" + start + r"\s*(.*?)\s*" + end + r"[ \t]*(?:\n|$)"
    match = re.search(pattern, text, re.S)
    if not match:
        raise ValueError("Cannot isolate the marked registration")
    layout = ET.fromstring(match.group(1))
    if (layout.tag != "layout" or layout.findtext("configItem/name") != sid
            or layout.findtext("configItem/shortDescription") != "uok"
            or not (layout.findtext("configItem/description") or "").startswith("UOK - ")):
        raise ValueError("Marked entry does not match the legacy UOK format")
    parsed = ET.fromstring(text)
    if sum(e.findtext("configItem/name") == sid
           for e in parsed.findall("./layoutList/layout")) != 1:
        raise ValueError("Ambiguous global layout name")
    updated = (text[:match.start()] + text[match.end():]).encode("utf-8")
    ET.fromstring(updated)
    # This migration handles the marked XML + symbols format only. Never
    # guess how to delete unrelated rule lines or other registry entries.
    for name in ("evdev", "base", "base.xml", "evdev.lst", "base.lst"):
        p = root / "rules" / name
        if p.exists() and p.resolve() != registry:
            if re.search(r"(?<![\w-])" + re.escape(sid) + r"(?![\w-])",
                         p.read_text(encoding="utf-8")):
                raise ValueError(f"Additional reference requires review: {p}")
    for path in (symbols, Path("/usr/share/X11/xkb/symbols") / sid):
        q = subprocess.run(["dpkg-query", "-S", str(path)], capture_output=True, text=True)
        if q.returncode != 1 or "no path found" not in q.stderr.lower():
            # dpkg diagnostics can be localized: force C locale at the caller.
            raise ValueError(f"Cannot prove symbols are not package-owned: {path}")
    return registry, symbols, original, updated


def verify_sources(sid):
    raw = subprocess.check_output(["gsettings", "get",
        "org.gnome.desktop.input-sources", "sources"], text=True).strip()
    if raw.startswith("@a(ss) "):
        raw = raw[7:]
    sources = ast.literal_eval(raw)
    if not isinstance(sources, list) or any(
        not isinstance(s, tuple) or len(s) != 2 or
        not all(isinstance(v, str) for v in s) for s in sources):
        raise ValueError("Cannot verify GNOME input sources")
    if any(k == "xkb" and (v == sid or v.startswith(sid + "+")) for k, v in sources):
        raise ValueError("Remove the legacy source in GNOME Settings first")


def replace(path, data, metadata):
    fd, temp = tempfile.mkstemp(prefix=".uok-legacy-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            os.fchown(stream.fileno(), metadata.st_uid, metadata.st_gid)
            os.fchmod(stream.fileno(), stat.S_IMODE(metadata.st_mode))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("id")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--root-apply", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    os.environ["LC_ALL"] = "C"
    root = Path("/usr/share/X11/xkb").resolve(strict=True)
    registry, symbols, original, updated = plan(root, args.id)
    if not args.root_apply:
        if os.geteuid() == 0:
            raise ValueError("Run as your desktop user, not root")
        verify_sources(args.id)
        status = "Unpackaged symbols" if symbols.exists() else "Symbols already absent"
        print(f"Marked legacy registration: {registry}\n{status}: {symbols}", flush=True)
        if not args.apply:
            print("Dry run. No changes.")
            return
        subprocess.run(["sudo", sys.executable, str(Path(__file__).resolve()),
                        args.id, "--root-apply"], check=True)
        return
    if os.geteuid() != 0 or not os.environ.get("SUDO_UID"):
        raise ValueError("Use --apply as the desktop user")
    # Root stage repeats all ownership and format checks. It is intentionally
    # not a general-purpose privileged file deletion helper.
    backup = Path(tempfile.mkdtemp(prefix="uok-legacy-", dir="/var/backups"))
    shutil.copy2(registry, backup / "evdev.xml")
    had_symbols = symbols.exists()
    if had_symbols:
        shutil.copy2(symbols, backup / args.id)
    metadata = registry.stat()
    if (registry.read_bytes() != original or symbols.is_symlink()
            or symbols.exists() != had_symbols
            or (had_symbols and symbols.read_bytes() != (backup / args.id).read_bytes())):
        raise ValueError("Files changed during backup; retry")
    replace(registry, updated, metadata)
    try:
        if had_symbols:
            symbols.unlink()
    except OSError:
        replace(registry, original, metadata)
        raise
    print(f"Legacy registration removed. Backup: {backup}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, ET.ParseError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc))
