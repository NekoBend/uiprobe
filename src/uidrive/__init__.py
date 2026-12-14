"""uidrive: send input to an Android device.

Taps, swipes, scrolls, key presses and typed text, and the paste route that
types text through the device clipboard.
"""

# uidrive reads through uiprobe's read layer, and importing any module of
# uiprobe first runs the package `uiprobe`, which in turn imports uidrive
# (through `uiprobe.device.Device`). Importing a read module here first makes
# every entry point (`import uidrive.input` as much as `import uiprobe`) go
# through `uiprobe` before any module of uidrive starts, so the two packages
# never wait for each other half-loaded.
import uiprobe.device.screen  # noqa: F401
