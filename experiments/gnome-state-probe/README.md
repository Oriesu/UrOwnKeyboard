# State-driven group experiment (GNOME Shell 50.1)

This separate extension uses the published **original** Dvorak symbols with
normal modifier keys. It does not use the SetGroup multi-action probe. It
creates a private pair [uok_state_probe, us+altgr-intl] plus Shell's normal
locale fallback. The reference variant retains AltGr (Mod5) in the reference
group too. Verify that assumption on the actual installed xkb-data.

On Clutter keymap state changes it reads the effective modifier mask and
requests group 1 for Ctrl, left Alt or Super; Mod5 takes priority and selects
group 0. No individual SetGroup actions, no global XKB writes, no keyd.
Mutter 50.1 processes the request asynchronously in the input thread. The
extension reuses the same keymap description and serializes its requests
with native source activation. It cannot guarantee that the next physical
key has not already been processed. Do not treat this as a production fix.

## Install explicitly

From the repository root:

```bash
uok create-state-probe dvorak_esprog
uok list
gnome-extensions disable group-probe@urownkeyboard
EXT="$HOME/.local/share/gnome-shell/extensions/state-probe@urownkeyboard"
mkdir -p "$EXT"
cp experiments/gnome-state-probe/{metadata.json,extension.js} "$EXT/"
```

The command creates a dedicated copy, publishes it and appends its verified
source without changing other sources or the active layout. It can be retried
if registration failed. Log out/in so the new extension and layout are discovered.
Enable state-probe@urownkeyboard explicitly. Do not enable both experimental
extensions together. The original source bridge may stay enabled.

Run uok activate state_probe && xkbcli interactive-wayland. Test both Ctrl,
both Super, left Alt, simultaneous presses and both release orders. Test
AltGr alone and with Ctrl pressed before/after AltGr. First do deliberate
presses, then rapid Ctrl+C/Ctrl+V and ordinary typing immediately after
release. Check actual applications, native GNOME switching, Super+Space,
and native Spanish/German. A slow test passing is insufficient.

Rollback: select a native layout, disable state-probe@urownkeyboard and run
`uok delete state_probe` to detach, unpublish and delete the test profile.
The earlier group-probe extension and the original profile are unchanged.

## Manual shortcuts (experimental)

The shared shortcut model supports a reference and explicit physical-key bindings.
The state backend currently implements only ASCII-letter remaps with unchanged
Ctrl/Alt/Super modifiers (optional Shift), no AltGr overrides, and a maximum of
two distinct shortcut maps besides the base and GNOME locale groups. Other action
types (disable, desktop action, command, changed output modifiers) are modelled
but explicitly rejected by this backend. No commands are executed.

To replace the old experiment, disable its extension before deleting the profile:

```bash
uok activate es
gnome-extensions disable state-probe@urownkeyboard
uok delete state_probe
uok create-state-probe dvorak_esprog --shortcuts experiments/gnome-state-probe/manual-example.json
```

Copy the updated extension as above, log out/in, enable it, and select state_probe.
The example remaps physical H (AC06) with Ctrl or Ctrl+Shift to logical Z with
those modifiers. Other shortcut combinations use QWERTY. Verify Ctrl+H undo,
Ctrl+Shift+H redo, Alt+H unchanged, normal typing, and AltGr before/after Ctrl.
The compiler validates the generated multi-group map with libxkbcommon before
publication. Application behavior and asynchronous group races still need testing.
