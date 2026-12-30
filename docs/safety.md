# Safety

uiprobe is alpha software. It only reads, but for the temporary folder of a dump with one file in it (below); the tools built on it change the device. This page gathers the safety notes. Most notes below restate the other pages in short form; the links lead to the full rules.

## What is sent

### uiprobe: reads only

uiprobe sends only reads, with one exception: for a dump (`dump`, `find` and `Device.dump`), uiprobe makes a temporary folder on the device, `uiautomator` writes its XML to one file in it, and uiprobe then tries to remove the file and the folder ([when they can remain](network.md)). Its requests include, for example, `uiautomator dump`, `cat`, `getprop`, `dumpsys`, `screencap`, `wm size` and `cmd package resolve-activity`. No code here sends input, starts or stops an app, changes the clipboard or makes the device vibrate. See [Layers](development.md#layers).

From Python, a `Device` made with `pin=True` narrows what can happen when another device takes the place of the one that was read. It does not rule everything out: see [What the pin does not see](python.md#what-the-pin-does-not-see).

### The tools built on uiprobe

[stateset](https://github.com/NekoBend/stateset), [uidrive](https://github.com/NekoBend/uidrive) and the crawler, [uicrawl](https://github.com/NekoBend/uicrawl), are distributions of their own. stateset starts and stops apps and makes the device vibrate. uidrive sends real input to whatever screen is showing, in any app, and presses what you name. A pressing crawl sends real input through uidrive, and starts and stops the app through stateset. What each of them sends, what it refuses and what its checks cannot see is described in its own documentation (safety notes of [stateset](https://github.com/NekoBend/stateset/blob/main/docs/safety.md) and [uidrive](https://github.com/NekoBend/uidrive/blob/main/docs/safety.md)). Read that before you use one of them.

Details: [Commands](commands.md).

## Real devices and test accounts

- Use an emulator, or a test device with test accounts. Do not run uiprobe on a phone that holds your own accounts, payment methods or messages.
- A command that reads one device uses the one given with `-s`, else the one named in `ANDROID_SERIAL`, else the only ready device. Run `uiprobe devices` first: it lists all of them, also with `-s`, and with `--json` it also asks ready ones for their API level and whether they are emulators ([Listing devices](commands.md#listing-devices)).
- The tools have been checked mostly on Android emulators, and in a few supervised runs on Samsung Galaxy phones (Android 16 and 17, including a foldable); other devices and Android versions may behave differently.
- When `dumpsys window` shows several displays (a foldable with a cover screen) or an unusual focused-display line, the foreground app and the focused window are read only while display 0 is the focused display: the foreground from the device-wide resumed activity, the focused window only when exactly one display has a focused window and that window is on display 0. Otherwise they are unknown, so `stateset launch` fails with `not_in_front`. That the resumed activity is printed once for the whole device was seen on one capture only (SM-F776B, Android 17, phone open). The focus reading is best effort against forged window titles. Accepted limits, where an app's window title can mislead it: while no display has a focused window, a title that forges a display header and a focus line together is read as the focus; if `dumpsys activity activities` has no genuine resumed line, a title can supply agreeing resumed lines, and the foreground becomes that package (on one display, the same holds without a genuine `mFocusedApp` line, as before); and a focused window whose title changes between the focus read and the owner read can have its title text taken as owner lines, so the focus is given to another package and uid. While a foldable is being opened or closed, the foreground can be misread if the focus moves between the window read and the activity read. Window titles can also move the reading the other way: a line break in a title can split a window block's header from its `mDisplayId=` line (that window then counts on no display), and a title that imitates a second window block on a single display makes uiprobe take the device for one with several displays, so more of these answers are unknown.

## Terms of service

Automating an app you do not own may break its terms of service. Read them first, and prefer your own builds and test environments.

## Personal data in dumps

- A dump holds the text on the screen, which may include personal data such as names, addresses and messages. Check saved screens before you share them, also in an issue.
- A screenshot (`uiprobe screenshot`, `Device.screenshot`) can contain personal data too, like a dump, and an image can show what no text names, so look at it before you share it.
- Android lets an app forbid screenshots of a screen (`FLAG_SECURE`), but `uiautomator` still returns that screen's structure and text. So a dump of such a screen, and any copy of it you save, contains that text, which may include personal data. For example, on Android emulators at API 24 and API 36, Chrome's Incognito tab had `FLAG_SECURE`: Android's screenshot command, `screencap`, gave empty output on API 24 and an almost entirely black image on API 36, while `uiautomator dump` and `uiprobe dump` returned the full tree with its text.

## Sharing a tap window diagnosis

- `uiprobe diagnose tap-window` sends one command to the device, `dumpsys input`, which only reads; it presses nothing and changes nothing on the device. With `--package PKG` it first reads `dumpsys package PKG` (the app's uid, as the crawl reads it), which only reads too.
- `dumpsys input` holds device values: window titles and app names, the uids and pids of apps, screen coordinates, display ids such as `uniqueId=local:...`, the names of input devices, and on some devices more. uiprobe reads it in memory and never saves or prints it.
- By default the report holds only uiprobe's own words and numbers it counted: the reader's verdict (reason, rule, line number), whether it took a list as display 0's and how many windows it read there, and for a few lines their kind (as the reader classified them) and length. No field name, value, flag, row or display number, orientation, sign or other character of `dumpsys input` is in it. Tests fill the captures with a serial, IMEI-like numbers, MAC and IP addresses, accounts, phone numbers, package names, window titles (also with field-like text or line breaks), quoted values, display ids and input device names, change them to other letters, digits, Unicode digits, signs, quotes and delimiters, mutate the outputs further, and check that the text, the JSON and the Python object hold only uiprobe's fixed words and numbers it counted.
- Errors are reported by their error code alone, never with the error's message, which can name the device or hold text it printed. A usage error of `diagnose` does not repeat the command line, which can hold a serial.
- `--package PKG` is not echoed: the report does not name it. Whether a `samsungFlags=0x1` (or `0x100000` or `0x100001`) window was accepted as its own, and a note that its uid could not be read, still tell something about that app on the device to anyone who knows which package was given.
- The lengths still say something about the device (how long a window title's line is), and so do the counts and the kinds the reader gave lines (how many windows it read; a window name with line breaks can change them). `--show-device-text` adds the indents and shapes of the lines, with field names, values, flag names and numbers from the device: window names and app text can appear there, with or without line breaks, and can hold a serial or personal data. The report's first line says so in that mode; read it before you share it. Details: [Diagnosing the tap window check](commands.md#diagnosing-the-tap-window-check).
