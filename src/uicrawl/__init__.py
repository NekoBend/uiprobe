"""uicrawl: crawl the screens of an Android app and read them as a tree.

The crawler (`crawl`, `crawl_driver`, `guards`), the settings file, the run
folder, the dry run (`crawl_preview`) and the tree of a saved run
(`crawl_tree`), with the desktop notification of a run that needs a person.
"""

# uicrawl reads and sends through uiprobe, and importing any module of uiprobe
# first runs the package `uiprobe`, which in turn imports uicrawl (for
# `crawl_run` and the names that moved here). Importing uiprobe here first
# makes every entry point (`import uicrawl.settings` as much as
# `import uiprobe`) go through `uiprobe` before any module of uicrawl starts,
# so the two packages never wait for each other half-loaded.
import uiprobe  # noqa: F401
