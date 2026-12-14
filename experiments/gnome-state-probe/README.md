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
uok import --name "State probe" --xkb "$HOME/.xkb/symbols/dvorak_esprog"
uok publish state_probe
uok list
gnome-extensions disable group-probe@urownkeyboard
EXT="$HOME/.local/share/gnome-shell/extensions/state-probe@urownkeyboard"
mkdir -p "$EXT"
cp experiments/gnome-state-probe/{metadata.json,extension.js} "$EXT/"
```

Add **State probe** (uok_state_probe) to GNOME's input sources, preserving
the existing native sources. Log out/in so the new extension is discovered.
Enable state-probe@urownkeyboard explicitly. Do not enable both experimental
extensions together. The original source bridge may stay enabled.

Run uok activate state_probe && xkbcli interactive-wayland. Test both Ctrl,
both Super, left Alt, simultaneous presses and both release orders. Test
AltGr alone and with Ctrl pressed before/after AltGr. First do deliberate
presses, then rapid Ctrl+C/Ctrl+V and ordinary typing immediately after
release. Check actual applications, native GNOME switching, Super+Space,
and native Spanish/German. A slow test passing is insufficient.

Rollback: select Spanish, disable state-probe@urownkeyboard, remove
uok_state_probe from the GNOME selector if desired; log out/in if needed.
The working group-probe extension and profile are unchanged.
