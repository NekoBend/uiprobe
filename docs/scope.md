# What uiprobe 0.1 does and does not do

This page is a map of what uiprobe does in its first alpha, to be tagged 0.1.0a1 (the code says 0.1.0a1.dev0 until then), and what it leaves out. It is short on purpose: it gives the defaults and the main rules, and each rule has conditions and settings that the linked pages spell out.

## What it is

uiprobe is a command line tool and a Python library. It uses only the Python standard library, [adbwire](https://github.com/NekoBend/adbwire) and [adbguest](https://github.com/NekoBend/adbguest), which themselves use only the standard library. It talks to the adb server (by default `127.0.0.1:5037`) and, through it, to one Android device or emulator. It reads the screen with `uiautomator dump`, and it can send input to the device. See [Network and privacy](network.md).

## Commands

Fourteen commands exist, in four programs: `uiprobe` (devices, dump, find, screenshot, diagnose) reads the device and sends no input; `uidrive` (tap, swipe, key, type) sends input; `stateset` (launch, vibrate) starts an app or makes the device vibrate; `uicrawl` (crawl, init, tree) previews and runs the crawl and works on its files. Below, the first group reads the device and sends no input, the second sends input, starts the app or makes the device vibrate, then comes the pressing crawl, and the last group works on files.

Reads the device and sends no input (`dump` writes one temporary file on the device and tries to remove it; see [Network and privacy](network.md)):

- `devices` lists the devices adb knows.
- `dump` prints the screen showing now (text tree, or JSON with `--json`; `--brief` is a shorter text view).
- `find` lists the visible elements of the screen that match all of the given `--text`, `--id` and `--desc` (at least one is needed), at most 20 of them.
- `screenshot -o PATH` saves a PNG file. A screen that forbids screenshots can give an empty result (older Android: the command fails with exit 16) or a mostly black image (seen on API 36); see [Taking a screenshot](commands.md#taking-a-screenshot).
- `uicrawl crawl PACKAGE` previews by default: it judges the screen showing now and presses nothing. It does not start the app (see [Crawling an app](uicrawl/crawl.md)).
- `diagnose tap-window` tells why the tap window check cannot read a device, in a report that by default holds no device values (`--show-device-text` changes that; see [Diagnosing the tap window check](commands.md#diagnosing-the-tap-window-check)).

Sends input or starts the app on whatever screen is showing, or makes the device vibrate, with no deny words:

- `uidrive tap` (also `--long`), `swipe` (also `--direction` to scroll), `key` and `type`. `key` refuses device-wide keys such as power and calls always, and volume, media and others by default (the settings file's `[keys]` can change those). `type` sends printable ASCII only.
- `stateset launch PACKAGE` starts the app through its launcher activity (`am start -W --user current`). With `--restart` it first stops the app with `am force-stop --user current`.
- `stateset vibrate` makes the device vibrate once (`--ms`, 1 to 5000, default 500), a device send of its own kind: not input to the screen, one shell request in which the device reads its API level and runs at most one `cmd vibrator` or `cmd vibrator_manager` command chosen by it, none below API 26. uiprobe never requests force; the device's settings and policy can suppress the vibration, so exit 0 does not prove that the device vibrated (see [Making the device vibrate](stateset/commands.md#making-the-device-vibrate)).

Pressing crawl:

- `uicrawl crawl PACKAGE --press --out DIR`, or `uicrawl crawl PACKAGE --out DIR` when the settings file says `press = true`. It judges each screen with the preview's rules, taps what they allow, presses BACK, and starts the app again when it is stuck or another app comes to the front. Every step is written to the run folder (see [Run folder](uicrawl/run-folder.md)).

Files only, no device and no adb:

- `uicrawl init` writes the settings file `uiprobe.toml` and never overwrites a file.
- `uicrawl tree RUN_DIR` shows a run folder as a tree of screens: text, `--json`, or one HTML page with `--html OUT.html` (no script, nothing fetched).

Output: text by default, JSON with `--json` (schemas in [Output formats](output.md)). Errors have exit codes (same page).

## The Python API

```python
from uidrive import Device

device = Device()
screen = device.dump()
login = screen.find_one(text="Log in")
device.tap(login)
```

`uiprobe.Device` (reads only) and `Screen`, `uidrive.Device` (input), `stateset.Device` (app start and stop, vibration), `uicrawl.preview()` (the dry run) and `uicrawl.crawl_run()` (the pressing crawl, alpha, on a `uicrawl.Device`) are the main names. See [Python API](python.md), [uidrive](uidrive/python.md), [stateset](stateset/python.md) and [uicrawl](uicrawl/python.md).

## What a crawl presses and what it never presses

The preview and the pressing crawl use the same rules, and the pressing crawl adds live checks before each send (the pin, the window at the tap point, the focus, the time limit). The rules below are defaults: the settings file holds the words and switches, with the keys named here (see [Settings file](settings.md)). The reasons are listed in [Crawling an app](uicrawl/crawl.md).

Where it presses:

- Only on an emulator. A device that is not an emulator, or whose check cannot be read, is refused (exit 17) unless `--allow-real-device` is given. The settings file cannot give that permission: it is needed on every run.
- By default only in the app named on the command line. A screen of another package gets no tap; the crawl starts the app again instead. Packages named under `[rules] also_target` count as the app (never `com.android.systemui` or the home app); see [Listing more apps](safety.md#listing-more-apps-also_target).
- By default only where the window at the tap point belongs to the app, read right before the tap. `--no-tap-window-check` turns this off, and a window can still change between the read and the tap (see [Safety](safety.md)).
- Not in the screen-edge areas, where a press would pull the status bar or a gesture. The sizes are the settings `edge_top_px`, `edge_bottom_px` and `edge_side_px` (24, 32 and 30 in the file `init` writes; they come from an API 36 emulator).

What it does not press:

- By default, anything with a deny word (`[deny] words`) in its text, description, hint or resource id. The built-in list has Japanese, English, Chinese, Spanish and French words for buying, paying, sending, deleting, signing in and out, turning things off and more. `[deny] except` and `[deny] except_phrases` let words and named rows through; both are empty by default.
- Confirm buttons (`[confirm] words`: "OK", "Yes", "Allow", ...) when a deny word is anywhere on the screen, and the positive button of a dialog (`refuse_dialog_confirm`, default `true`).
- Every element of a screen that holds an irreversibility phrase (`[irreversible] phrases`: "cannot be undone", `元に戻せません`, ...), while `refuse_irreversible_screens` is `true` (the default).
- By default, switches, checkboxes and radio buttons and rows that hold one (`skip_toggles`), and sliders and rows that hold one (`skip_sliders`), because a tap changes a value.
- Text fields and password fields, always: no setting turns this off. The crawl never types: it sends only taps, BACK, the app's start and stop, and, if you ask, wheel scrolls and one vibration after the run (`--notify-device`).
- By default, elements with no label (`tap_unlabeled`, `--tap-unlabeled`), elements whose label is only a number (`skip_number_only`) and toolbar up buttons (`skip_navigate_up`). Disabled elements, covered elements and permission dialogs are not pressed either.

When it sends BACK:

- On a screen of the app, to go back or close the keyboard. It goes only to a window of the app, judged at the last read before the key (the focus can change after that).
- On a screen of another app only with `--back-on-other-screens` or the setting `back_on_other_screens = true` (`--no-back-on-other-screens` turns it off for one run). That BACK reaches whichever window has the focus, so it is off by default.

Scrolling:

- Off by default. `--scroll` or `scroll_lists = true` turns a mouse wheel over a list on a screen with nothing left to press (or at the depth limit), one way only, never a swipe, and only when the device's `input` usage lists the wheel scroll (see [A wheel scroll from the crawl](safety.md#a-wheel-scroll-from-the-crawl)).

Limits and restart:

- The file `uicrawl init` writes sets 300 actions, 30 minutes and a depth of 5 screens on one path (`[limits]`, or `--actions`, `--minutes` and `--depth`). A run can stop earlier for other reasons, and a read in progress can run past the time limit (see [Pressing crawl](uicrawl/crawl.md#pressing-crawl---press)).
- By default it force-stops the app first, which loses unsaved state. `--no-restart` skips only that first force-stop: the launcher activity is still started, and later relaunches still force-stop the app.

Records:

- By default the run folder keeps the screens' texts (row names, labels and other visible text), so it can hold what the app showed. `--no-record-text` (or `record_text = false` in the settings file) keeps all screen texts out of it.
- Password fields are never written to the run folder with their text (no switch). Screenshots (`--screenshots`) are pixels and can show a password's characters; `--no-record-text` refuses them.

## Known limits

The guards are word lists and structure checks on what `uiautomator` reports. They cannot see pixels, icon-only buttons without labels, or what a press leads to. Words over-block (`Posture` begins with `post`). Details and accepted limits: [Safety](safety.md).

## Platforms

- Python 3.12 or newer. CI runs Linux and Windows with Python 3.12, 3.13 and 3.14. macOS is not tested in CI. On Windows no test runs `adb start-server` as a real program (see [README](../README.md#requirements) and [Development](development.md)).
- Needs `adb` and a device or emulator that adb sees.
- The guards have been checked mostly on Android emulators, and in a few supervised runs on Samsung Galaxy phones (Android 16 and 17, including a foldable); other devices and Android versions may behave differently. The docs name no supported range of Android versions. They mention API levels 24 to 37. The window list is read in two older forms, API 24 to 28 and API 29 to 30, besides the current one. Typing was checked at API 24, 30 and 36, and wheel input at API 36 and 37. Samsung phones were checked at API 36 and, on a foldable, Android 17.

## Not supported

- Typing anything but printable ASCII (0x20 to 0x7E) with plain `type`. It refuses other characters before anything is sent: non-ASCII text, a newline or tab (use `key enter`), other control characters and empty text. Non-ASCII text goes through `type --via clipboard`, which overwrites the device clipboard (see [Non-ASCII text](uidrive/commands.md#non-ascii-text-such-as-japanese)); a newline or tab is refused there too.
- Crawling an app on a rotated display (landscape): every tap is refused while the check is on.
- A foldable's cover screen: while it has the focus, the foreground app is unknown and nothing is pressed.
- Operating an app by typing, long presses or swipes in a crawl. Other ways of operating the app are planned.
- Signing in or filling forms in a crawl: it never types, and its deny words refuse sign-in and buying buttons.
- Host names for the adb server (an IP address or `localhost` only).
