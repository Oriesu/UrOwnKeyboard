"""Conservative legacy activation helpers for unsupported Wayland profiles."""
from .result import ActivationResult
from .profiles import unsupported_gnome_wayland_message


def reset_gnome_wayland_to_safe_source(app, index=0, ibus_engine="xkb:es::spa"):
    # Do not change the user's active source or keyd as a side effect of refusal.
    return None


def block_custom_profile_in_gnome_wayland(app, profile):
    return ActivationResult.fail(unsupported_gnome_wayland_message(profile) +
                                 "\n\nNo se ha aplicado ni XKB ni keyd.")
