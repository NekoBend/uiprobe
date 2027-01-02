# What uiprobe 0.1 does and does not do

This page is a map of what uiprobe does in its first alpha, to be tagged 0.1.0a1 (the code says 0.1.0a1.dev0 until then), and what it leaves out. It is short on purpose: it gives the defaults and the main rules, and each rule has conditions and settings that the linked pages spell out.

## What it is

uiprobe is a command line tool and a Python library. It uses only the Python standard library and [adbwire](https://github.com/NekoBend/adbwire), which itself uses only the standard library. It talks to the adb server (by default `127.0.0.1:5037`) and, through it, to one Android device or emulator. It reads the screen with `uiautomator dump`. It sends no input and starts no app; the only thing it writes on the device is a temporary folder with one file for each dump of the screen. See [Network and privacy](network.md).

## Commands

Five commands exist. They read the device and send no input (`dump` and `find` both dump the screen: that makes a temporary folder on the device with one file, which holds the text on the screen, and tries to remove both; see [Network and privacy](network.md)):

- `devices` lists the devices adb knows.
- `dump` prints the screen showing now (text tree, or JSON with `--json`; `--brief` is a shorter text view).
- `find` lists the visible elements of the screen that match all of the given `--text`, `--id` and `--desc` (at least one is needed), at most 20 of them.
- `screenshot -o PATH` saves a PNG file. A screen that forbids screenshots can give an empty result (older Android: the command fails with exit 16) or a mostly black image (seen on API 36); see [Taking a screenshot](commands.md#taking-a-screenshot).
- `diagnose tap-window` tells why the tap window check cannot read a device, in a report that by default holds no device values (`--show-device-text` changes that; see [Diagnosing the tap window check](commands.md#diagnosing-the-tap-window-check)).

Three more distributions are built on uiprobe: [stateset](https://github.com/NekoBend/stateset) starts and stops apps (`stateset launch`) and makes the device vibrate (`stateset vibrate`), [uidrive](https://github.com/NekoBend/uidrive) sends input (taps, swipes, keys and text), and [uicrawl](https://github.com/NekoBend/uicrawl) previews and runs a crawl of an app. What they send, and what they never press, is described there.

Output: text by default, JSON with `--json` (schemas in [Output formats](output.md)). Errors have exit codes (same page).

## The Python API

```python
from uiprobe import Device

device = Device()
screen = device.dump()
login = screen.find_one(text="Log in")
print(login.bounds, screen.tap_point(login))
```

`uiprobe.Device` (reads only) and `Screen` are the main names. See [Python API](python.md). To press the point, use [uidrive](https://github.com/NekoBend/uidrive).

## Platforms

- Python 3.12 or newer. CI runs Linux and Windows with Python 3.12, 3.13, 3.14 and 3.15, and tries the free-threaded builds 3.14t and 3.15t, where failing tests give a warning only. macOS is not tested in CI. The tests that run a fake adb shell script are skipped on Windows, so there no test runs `adb start-server` as a real program (see [Development](development.md)).
- Needs `adb` and a device or emulator that adb sees.
- The tools have been checked mostly on Android emulators, and in a few supervised runs on Samsung Galaxy phones (Android 16 and 17, including a foldable); other devices and Android versions may behave differently. The docs name no supported range of Android versions. They mention API levels 24 to 37. The window list is read in two older forms, API 24 to 28 and API 29 to 30, besides the current one. Typing was checked at API 24, 30 and 36. Samsung phones were checked at API 36 and, on a foldable, Android 17.

## Not supported

- Input to the screen: taps, swipes, keys and text. [uidrive](https://github.com/NekoBend/uidrive) sends it.
- Starting and stopping apps, and vibration. [stateset](https://github.com/NekoBend/stateset) does that.
- A foldable's cover screen: while it has the focus, the foreground app is unknown.
- Host names for the adb server (an IP address or `localhost` only).
