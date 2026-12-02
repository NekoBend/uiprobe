# What uiprobe 0.1 does and does not do

This page is a map of what uiprobe does in its first alpha, 0.1.0a1, and what it leaves out. It is short on purpose. Each section links to the page that has the exact rules.

## What it is

uiprobe is a command line tool and a Python library. It uses only the Python standard library. It talks to the adb server (by default `127.0.0.1:5037`) and, through it, to one Android device or emulator. It reads the screen with `uiautomator dump`, and it can send input to the device. See [Network and privacy](network.md).

## Commands

Thirteen commands exist. The first group only reads, the second sends input to the device, the last group works on files.

Reads the device and sends no input:

- `devices` lists the devices adb knows.
- `dump` prints the screen showing now (text tree, or JSON with `--json`; `--brief` is a shorter text view).
- `find` lists the elements of the screen that match `--text`, `--id` or `--desc`.
- `screenshot -o PATH` saves a PNG file. It fails on a screen that forbids screenshots.
- `crawl PACKAGE` previews by default: it judges the screen showing now and presses nothing. It does not start the app (see [Crawling an app](crawl.md)).
- `diagnose tap-window` tells why the tap window check cannot read a device, in a report without device values (see [Diagnosing the tap window check](commands.md#diagnosing-the-tap-window-check)).

Sends input or starts the app on whatever screen is showing, with no deny words:

- `tap` (also `--long`), `swipe` (also `--direction` to scroll), `key` and `type`. `key` refuses device-wide keys such as power and volume. `type` sends printable ASCII only.
- `launch PACKAGE` starts the app through its launcher activity (`am start -W`). With `--restart` it first stops the app with `am force-stop`.

Pressing crawl:

- `crawl PACKAGE --press --out DIR`, or `crawl PACKAGE --out DIR` when the settings file says `press = true`. It judges each screen with the preview's rules, taps what they allow, presses BACK, and starts the app again when it is stuck or another app comes to the front. Every step is written to the run folder (see [Run folder](run-folder.md)).

Files only, no device and no adb:

- `init` writes the settings file `uiprobe.toml` and never overwrites a file.
- `tree RUN_DIR` shows a run folder as a tree of screens: text, `--json`, or one HTML page with `--html OUT.html` (no script, nothing fetched).

Output: text by default, JSON with `--json` (schemas in [Output formats](output.md)). Errors have exit codes (same page).

## The Python API

```python
from uiprobe import Device

device = Device()
screen = device.dump()
login = screen.find_one(text="Log in")
device.tap(login)
```

`Device`, `Screen`, `preview()` (the dry run) and `crawl_run()` (the pressing crawl, alpha) are the main names. See [Python API](python.md).

## What a crawl presses and what it never presses

The preview and the pressing crawl use the same rules. The settings file holds the words and switches (see [Settings file](settings.md)). The reasons are listed in [Crawling an app](crawl.md).

Where it presses:

- Only on an emulator. A device that is not an emulator, or whose check cannot be read, is refused (exit 17) unless `--allow-real-device` is given. The settings file cannot give that permission: it is needed on every run.
- Only in the app named on the command line. A screen of another package gets no tap; the crawl starts the app again instead. Packages named under `[rules] also_target` count as the app (never `com.android.systemui` or the home app).
- Only where the window at the tap point belongs to the app. This check can be turned off with `--no-tap-window-check`.
- Never in the screen-edge areas, where a press would pull the status bar or a gesture.

What it does not press:

- Anything with a deny word in its text, description, hint or resource id. The built-in list has Japanese and English words for buying, paying, sending, deleting, signing in and out, turning things off and more. `[deny] except` and `[deny] except_phrases` let words and named rows through; both are empty by default.
- Confirm buttons ("OK", "Yes", "Allow", ...) when a deny word is on the screen, and the positive button of a dialog.
- Every element of a screen that says something cannot be undone ("cannot be undone", `元に戻せません`, ...).
- Switches, checkboxes and radio buttons, rows that hold one, and sliders (a tap changes a value).
- Text fields and password fields. The crawl never types: it sends only taps, BACK, the app's start and stop, and, if you ask, wheel scrolls.
- Elements with no label (unless `--tap-unlabeled`), elements whose label is only a number, disabled or covered elements, permission dialogs, and toolbar up buttons.

When it sends BACK:

- On a screen of the app, to go back or close the keyboard. BACK goes only to a window of the app.
- On a screen of another app only with `--back-on-other-screens` (or `back_on_other_screens = true`). That BACK reaches whichever window has the focus, so it is off by default.

Scrolling:

- Off by default. `--scroll` or `scroll_lists = true` turns a mouse wheel over a list on a screen with nothing left to press, one way only, never a swipe (see [A wheel scroll from the crawl](safety.md#a-wheel-scroll-from-the-crawl)).

Limits and restart:

- A pressing crawl stops after 300 actions or 30 minutes, and taps at most 5 screens deep on one path (the values `uiprobe init` writes; they come from `[limits]` in the settings file, or from `--actions`, `--minutes` and `--depth`).
- By default it force-stops the app first, which loses unsaved state. `--no-restart` skips the force-stop, but the launcher activity is still started.

Records:

- Password fields are never written to the run folder with their text. `--no-record-text` keeps all screen texts out of it.

## Known limits

The guards are word lists and structure checks on what `uiautomator` reports. They cannot see pixels, icon-only buttons without labels, or what a press leads to. Words over-block (`Posture` contains `post`). Details and accepted limits: [Safety](safety.md).

## Platforms

- Python 3.12 or newer. CI runs Linux and Windows with Python 3.12, 3.13 and 3.14. macOS is not tested in CI. On Windows no test runs `adb start-server` as a real program (see [README](../README.md#requirements) and [Development](development.md)).
- Needs `adb` and a device or emulator that adb sees.
- The guards have been checked mostly on Android emulators, and in a few supervised runs on Samsung Galaxy phones (Android 16 and 17, including a foldable); other devices and Android versions may behave differently. The docs name no supported range of Android versions. What they record: API levels 24 and 29 to 37 in various notes (for example typing at API 24, 30 and 36, wheel input at API 36 and 37), a Samsung API 36 phone, and one capture on a foldable phone with Android 17.

## Not supported

- Typing text outside printable ASCII, a newline or a tab. `type` refuses them before anything is sent.
- Crawling an app on a rotated display (landscape): every tap is refused while the check is on.
- A foldable's cover screen: while it has the focus, the foreground app is unknown and nothing is pressed.
- Operating an app by typing, long presses or swipes in a crawl. Other ways of operating the app are planned.
- Signing in or filling forms in a crawl: it never types, and its deny words refuse sign-in and buying buttons.
- Host names for the adb server (an IP address or `localhost` only).
