# What uiprobe 0.1 does and does not do

This page is a map of what uiprobe does in its first alpha, to be tagged 0.1.0a1 (the code says 0.1.0a1.dev0 until then), and what it leaves out. It is short on purpose: it gives the defaults and the main rules, and each rule has conditions and settings that the linked pages spell out.

## What it is

uiprobe is a command line tool and a Python library. It uses only the Python standard library, [adbwire](https://github.com/NekoBend/adbwire) and [adbguest](https://github.com/NekoBend/adbguest), which themselves use only the standard library. It talks to the adb server (by default `127.0.0.1:5037`) and, through it, to one Android device or emulator. It reads the screen with `uiautomator dump`, and it can send input to the device. See [Network and privacy](network.md).

## Commands

Eleven commands exist, in three programs: `uiprobe` (devices, dump, find, screenshot, diagnose) reads the device and sends no input; `uidrive` (tap, swipe, key, type) sends input; `stateset` (launch, vibrate) starts an app or makes the device vibrate. Below, the first group reads the device and sends no input, and the second sends input, starts the app or makes the device vibrate.

Reads the device and sends no input (`dump` writes one temporary file on the device and tries to remove it; see [Network and privacy](network.md)):

- `devices` lists the devices adb knows.
- `dump` prints the screen showing now (text tree, or JSON with `--json`; `--brief` is a shorter text view).
- `find` lists the visible elements of the screen that match all of the given `--text`, `--id` and `--desc` (at least one is needed), at most 20 of them.
- `screenshot -o PATH` saves a PNG file. A screen that forbids screenshots can give an empty result (older Android: the command fails with exit 16) or a mostly black image (seen on API 36); see [Taking a screenshot](commands.md#taking-a-screenshot).
- `diagnose tap-window` tells why the tap window check cannot read a device, in a report that by default holds no device values (`--show-device-text` changes that; see [Diagnosing the tap window check](commands.md#diagnosing-the-tap-window-check)).

Sends input or starts the app on whatever screen is showing, or makes the device vibrate, whatever the element says that it presses:

- `uidrive tap` (also `--long`), `swipe` (also `--direction` to scroll), `key` and `type`. `key` refuses device-wide keys such as power and calls always, and volume, media and others by default (the settings file's `[keys]` can change those). `type` sends printable ASCII only.
- `stateset launch PACKAGE` starts the app through its launcher activity (`am start -W --user current`). With `--restart` it first stops the app with `am force-stop --user current`.
- `stateset vibrate` makes the device vibrate once (`--ms`, 1 to 5000, default 500), a device send of its own kind: not input to the screen, one shell request in which the device reads its API level and runs at most one `cmd vibrator` or `cmd vibrator_manager` command chosen by it, none below API 26. uiprobe never requests force; the device's settings and policy can suppress the vibration, so exit 0 does not prove that the device vibrated (see [Making the device vibrate](stateset/commands.md#making-the-device-vibrate)).

A second distribution, [uicrawl](https://github.com/NekoBend/uicrawl), is built on these tools: it previews and runs a crawl of an app. What it presses, and what it never presses, is described there.

Output: text by default, JSON with `--json` (schemas in [Output formats](output.md)). Errors have exit codes (same page).

## The Python API

```python
from uiprobe import Device

device = Device()
screen = device.dump()
login = screen.find_one(text="Log in")
print(login.bounds, screen.tap_point(login))
```

`uiprobe.Device` (reads only) and `Screen`, `uidrive.Device` (input), and `stateset.Device` (app start and stop, vibration) are the main names. See [Python API](python.md), [uidrive](uidrive/python.md) and [stateset](stateset/python.md).

## Platforms

- Python 3.12 or newer. CI runs Linux and Windows with Python 3.12, 3.13 and 3.14. macOS is not tested in CI. On Windows no test runs `adb start-server` as a real program (see [README](../README.md#requirements) and [Development](development.md)).
- Needs `adb` and a device or emulator that adb sees.
- The tools have been checked mostly on Android emulators, and in a few supervised runs on Samsung Galaxy phones (Android 16 and 17, including a foldable); other devices and Android versions may behave differently. The docs name no supported range of Android versions. They mention API levels 24 to 37. The window list is read in two older forms, API 24 to 28 and API 29 to 30, besides the current one. Typing was checked at API 24, 30 and 36. Samsung phones were checked at API 36 and, on a foldable, Android 17.

## Not supported

- Typing anything but printable ASCII (0x20 to 0x7E) with plain `type`. It refuses other characters before anything is sent: non-ASCII text, a newline or tab (use `key enter`), other control characters and empty text. Non-ASCII text goes through `type --via clipboard`, which overwrites the device clipboard (see [Non-ASCII text](uidrive/commands.md#non-ascii-text-such-as-japanese)); a newline or tab is refused there too.
- A foldable's cover screen: while it has the focus, the foreground app is unknown, so `stateset launch` fails (exit 15, `not_in_front`).
- Host names for the adb server (an IP address or `localhost` only).
