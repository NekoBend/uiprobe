"""stateset: change the state of an Android device.

Start and stop an app, vibrate, and put text on the clipboard and clear it.
"""

# stateset reads through uiprobe's read layer, and importing any module of
# uiprobe first runs the package `uiprobe`, which in turn imports stateset
# (through `uiprobe.device.Device`). Importing a read module here first makes
# every entry point (`import stateset.apps` as much as `import uiprobe`) go
# through `uiprobe` before any module of stateset starts, so the two packages
# never wait for each other half-loaded.
import uiprobe.device.screen  # noqa: F401
