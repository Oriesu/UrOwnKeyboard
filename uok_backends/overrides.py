"""Legacy indicator hook. GNOME now uses explicit native activation routes."""


def install(app):
    # Kept for older imports. Never monkey-patch the global subprocess module.
    return None
