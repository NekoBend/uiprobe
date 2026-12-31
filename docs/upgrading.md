# Upgrading from an older version

Older versions of uiprobe contained some of the packages `adbwire`, `adbguest`, `stateset`, `uidrive` and `uicrawl`. Each is a distribution of its own now. The safe way is the same for every old version:

1. Uninstall the old uiprobe first: `pip uninstall uiprobe` or `uv tool uninstall uiprobe`.
2. [Install uiprobe](../README.md#installation) again. That installs adbwire too; adbguest is no longer installed with it.
3. Install the other tools that you use from their own repositories ([stateset](https://github.com/NekoBend/stateset), [uidrive](https://github.com/NekoBend/uidrive), [uicrawl](https://github.com/NekoBend/uicrawl)). Their commands do not come with uiprobe any more.

Without step 1, `pip install --upgrade` can report success and leave the old uiprobe in place, because the snapshots before the first release share one version number.

## When packages were mixed

A package that is installed beside an old uiprobe that contains it shares its files with it. Removing or reinstalling that uiprobe then takes the files of the other package away: a command is missing or fails, for example with `No module named 'adbwire'`, and `pip check` finds nothing wrong. The simplest repair is a new virtual environment. To repair the old one, uninstall uiprobe and every one of the five packages that is installed (`pip uninstall uiprobe adbwire adbguest stateset uidrive uicrawl`; names that are not installed are skipped), and install what you need again.

## Security fixes that older snapshots lack

All snapshots before the first release share one version number, so compare the commit that you installed. If you do not know it, install uiprobe again as described above.

- **Before `6c55087` (2026-12-31):** every command that dumps the elements of the screen, such as `dump` and `find`, had the device write them to a file in `/data/local/tmp`, and uiprobe then tried to remove that file. On emulators with Android 7, 16 and 17 its mode was 666, which gives every user of the device the right to read and change it. Another user, tried through `su`, could change it on all three and read it on Android 16 and 17 (not measured on 7). Whether an ordinary app can reach the file was not tried. Now each dump has a folder of its own that only the shell user can enter. [Network and privacy](network.md) says how to remove a file that stayed.
- **From `8258ac0` (2026-12-08) to before `c30b642` (2026-12-31):** these snapshots could paste text through the device clipboard (`uiprobe type --via clipboard`, later `uidrive type --via clipboard`, and `Device.paste_text()`) with a helper that another app on the device could have changed before it started. Do not use them for that; [stateset's changelog](https://github.com/NekoBend/stateset/blob/main/CHANGELOG.md#security) says what to do.
