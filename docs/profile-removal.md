# Complete profile removal

For verified user-XKB publications, `uok delete ID` now detaches the
configured GNOME Wayland source (switching to another configured source
if necessary), unpublishes owned symbols/registry/types and removes the
local profile. `uok unpublish ID` keeps the local profile. The indicator
uses the same publication removal logic. Unknown ownership, unknown
GNOME state, the last input source and unsupported sessions remain
protected. No sudo is used in the ordinary path.

For the legacy global format (before the user-XKB backend), use the
explicit one-time migration helper from the repository root:

```bash
python3 scripts/cleanup-legacy-xkb.py layers_probe
python3 scripts/cleanup-legacy-xkb.py layers_probe --apply
uok delete layers_probe
```

The first invocation is read-only. The second asks for sudo, validates
the exact old UOK XML marker pair, refuses package-owned symbols and
additional rule references, saves a backup under /var/backups, then
removes only the identified registration and symbols. Remove any
configured legacy source before running it. It is not a general global
XKB writer, and intentionally refuses unfamiliar legacy formats.
