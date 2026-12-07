#!/usr/bin/env bash
# The previous script overwrote GNOME sources, keyd state and package-managed
# XKB files. Keep this entry point as an explicit refusal until migration exists.
echo "Automatic GNOME Wayland recovery is disabled in this transition branch." >&2
echo "Run uok doctor and uok cleanup-wayland --dry-run for read-only diagnostics." >&2
echo "Do not restore old XKB backups over a different xkb-data version." >&2
exit 2
