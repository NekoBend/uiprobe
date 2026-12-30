# Upgrading from an older version

Older versions of uiprobe contained some of the packages `adbwire`, `adbguest`, `stateset`, `uidrive` and `uicrawl`. Each is a distribution of its own now. The safe way is the same for every old version:

1. Uninstall the old uiprobe first: `pip uninstall uiprobe` or `uv tool uninstall uiprobe`.
2. [Install uiprobe](../README.md#installation) again. That installs adbwire too; adbguest is no longer installed with it.
3. Install the other tools that you use from their own repositories ([stateset](https://github.com/NekoBend/stateset), [uidrive](https://github.com/NekoBend/uidrive), [uicrawl](https://github.com/NekoBend/uicrawl)). Their commands do not come with uiprobe any more.

Without step 1, `pip install --upgrade` can report success and leave the old uiprobe in place, because the snapshots before the first release share one version number.

## When packages were mixed

A package that is installed beside an old uiprobe that contains it shares its files with it. Removing or reinstalling that uiprobe then takes the files of the other package away: a command is missing or fails, for example with `No module named 'adbwire'`, and `pip check` finds nothing wrong. The simplest repair is a new virtual environment. To repair the old one, uninstall uiprobe and every one of the five packages that is installed (`pip uninstall uiprobe adbwire adbguest stateset uidrive uicrawl`; names that are not installed are skipped), and install what you need again.
