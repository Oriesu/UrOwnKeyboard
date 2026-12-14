# GNOME Shell 50: isolated group experiment

Requires the already published `uok_group_probe` with left Ctrl performing
SetMods(Control) and SetGroup(+1). The experiment was designed against Shell
50.1's private KeyboardManager API. It is not installed by install.sh and
does not replace the input-source bridge.

The experimental extension removes only uok_group_probe from the native
grouping pass and gives it an independent pair [probe, us]. Shell appends
its usual locale fallback. US is not added to GSettings or to the native
input-source list. Other sources retain the stock grouping algorithm.
The extension does not alter XKB files, keyd or global configuration.

Install explicitly from the repository root:

```bash
EXT="$HOME/.local/share/gnome-shell/extensions/group-probe@urownkeyboard"
mkdir -p "$EXT"
cp experiments/gnome-group-probe/{metadata.json,extension.js} "$EXT/"
```

Log out/in if the extension is not discovered. Enable it explicitly with
`gnome-extensions enable group-probe@urownkeyboard`. Keep the native
sources and add uok_group_probe, then activate it through the ordinary
selector or CLI. Verify the effective group and Ctrl with
`xkbcli interactive-wayland`, then test real applications. Check that
native layouts retain their shortcuts, Super+Space works and the hidden US
reference is not an extra source in the selector. Test multiple source
orders. Only left Ctrl is in scope. This is not a production backend.

Rollback: select a normal source, disable the probe extension, remove
uok_group_probe from native settings if desired, and log out/in if needed.
The separate source bridge stays enabled. No installer changes.
