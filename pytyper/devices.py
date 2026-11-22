"""Interception device discovery and configuration."""

import interception


def list_devices():
    """Return (keyboard_numbers, mouse_numbers) that Interception can see."""
    ctx = interception.Interception()
    try:
        keyboards = [i for i in range(10) if ctx.devices[i].get_HWID()]
        mice = [i for i in range(10, 20) if ctx.devices[i].get_HWID()]
    finally:
        ctx.destroy()
    return keyboards, mice


def configure(keyboard=None, mouse=None):
    """Select devices on the global Interception context.

    Raises RuntimeError when no keyboard is available.
    """
    keyboards, mice = list_devices()
    if not keyboards:
        raise RuntimeError(
            "No keyboard device found. Install the Interception driver and reconnect the keyboard."
        )

    selected_keyboard = keyboards[0] if keyboard is None else keyboard
    selected_mouse = (mice[0] if mice else None) if mouse is None else mouse

    warnings = []
    if selected_keyboard not in keyboards:
        warnings.append(f"keyboard device {selected_keyboard} was not detected (found: {keyboards})")
    if mouse is not None and selected_mouse not in mice:
        warnings.append(f"mouse device {selected_mouse} was not detected (found: {mice})")

    interception.set_devices(keyboard=selected_keyboard, mouse=selected_mouse)
    return {
        "keyboard": selected_keyboard,
        "mouse": selected_mouse,
        "keyboards": keyboards,
        "mice": mice,
        "warnings": warnings,
    }
