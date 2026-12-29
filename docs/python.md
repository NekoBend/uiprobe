# Python API

```python
from uiprobe import Device

device = Device()  # or Device("emulator-5554")
screen = device.dump()

print(screen.package, screen.activity)
login = screen.find_one(resource_id="login")  # exactly one match, or an error
print(login.text, screen.tap_point(login))  # the point to tap; raises when covered

buttons = screen.find(text="ログイン")  # a list, possibly empty
print(screen.to_json(indent=2))
```

`uiprobe.Device` only reads. To press what you found, use `uidrive.Device`, which has every read of `uiprobe.Device` and the input ([uidrive from Python](uidrive/python.md)):

```python
from uidrive import Device

device = Device()
screen = device.dump()
point = device.tap(screen.find_one(resource_id="login"))  # returns the point pressed
```

Note: writing uiprobe's JSON (`Screen.to_json` and the `adbwire._json.dumps` the commands use) for user-supplied text that is not valid UTF-8 (a lone surrogate, as POSIX makes of undecodable command-line bytes) to a strict stream can raise `UnicodeEncodeError`; the command line escapes it (its output streams use `backslashreplace`).

`uiprobe` reads only. Two packages of the same distribution send: `uidrive` (input) and `stateset` (app start and stop, vibration). The crawler, [`uicrawl`](https://github.com/NekoBend/uicrawl), is a distribution of its own that is built on them. Two more packages are distributions of their own that are installed with uiprobe: [`adbwire`](https://github.com/NekoBend/adbwire) (the adb transport) and [`adbguest`](https://github.com/NekoBend/adbguest) (the clipboard helper). [Old names](#old-names) lists where each name of the earlier single package went.

`Device(serial=None, *, adb_server=None, adb=None, start_server=True, pin=False)` chooses the device when it is created. `pin=True` also pins it right then, so that a later request does not go to another device that takes the serial over, but for the exceptions under [What the pin does not see](#what-the-pin-does-not-see). The crawl of `uicrawl` needs such a device (see [its Python guide](https://github.com/NekoBend/uicrawl/blob/main/docs/python.md)). The answer with the identity of the device may have at most 64 KiB and may take 10 seconds in all; otherwise pinning raises `AdbError`. `uiprobe.devices()` lists devices, as `uiprobe.DeviceInfo` objects. Its `serial_exact` is `False` when the adb server sent a serial that is not valid UTF-8: `serial` then has U+FFFD in place of the bytes that could not be read, and a request by it does not reach that device and can reach another one. So `Device` refuses such a device (`DeviceNotFoundError` with `details["reason"]` `serial_not_exact`), and `uiprobe.device.device_details()` does not ask it for its API level. Like every `Device` of the tools it finds the adb executable before it first connects. An `adb` that is given is a path, or a name that is searched on `PATH`, by the rules of `--adb` (see [Environment variables](commands.md#environment-variables)), else `ValueError`; neither variable is read then. `pathlib` drops a leading `./`, so for a file in the current directory pass the string `"./adb"` or an absolute path, not `Path("./adb")`. Without it, adb is looked for only when the device would be allowed to start the adb server (no address chosen, `start_server=True` and no non-empty `ANDROID_ADB_SERVER_ADDRESS`), even when the server turns out to be running: `UIPROBE_ADB`, then `ADBWIRE_ADB`, then `PATH` and the SDK folders (see [Environment variables](commands.md#environment-variables)); a variable that names no file is a `ValueError`. Otherwise adb is not looked for at all. `Screen.find` selects visible elements (8 x 8 pixels or more) and `Screen.find_one` selects one element, both with the matching rules of `uiprobe find`: `text`, `resource_id` and `desc` are given together and must all match (AND). `text` is equal after surrounding whitespace is removed on both sides; only when nothing matches that way it is compared again with these invisible characters removed on both sides, so a literal match is never joined by one that needs the second reading, and a `text` that is empty without them is only compared literally (zero-width space, zero-width non-joiner, zero-width joiner, word joiner, byte order mark, soft hyphen, the left-to-right and right-to-left marks, the bidi embedding and override controls U+202A to U+202E, and the bidi isolates U+2066 to U+2069; no other character, no space; the element's `text` itself is not changed, and the `element_not_found` suggestions for `text` ignore them too), `resource_id` is equal to the full id or the part after `:id/`, and `desc` is equal. `Screen.visible_bounds(element)` returns the visible part of an element, or `None` when nothing of it is on the display or the part is narrower or lower than `uiprobe.model.MIN_VISIBLE_PX` (8) pixels. `Screen.require_visible(element)` returns the visible part or raises `ElementNotVisibleError` (`no_visible_part` or `too_small`); `Element.is_meaningful` is true for an element that is clickable or has a non-empty text, content description or hint. `Screen.hit_target((x, y))` returns the topmost meaningful element (clickable, or with a non-empty text, content description or hint; the last in document order) whose part on the display holds the point, or `None`; any meaningful element on top counts, whatever its size (the 8-pixel minimum applies to the element being pressed), the right and bottom edges are exclusive and an empty part never holds a point. `Screen.find_one` counts the matches over every element with a non-empty part on the display, whatever its size, so a 100 x 100 element and a 100 x 7 one with the same text are two matches (`MultipleElementsError`); a single match under 8 x 8 pixels raises `ElementNotVisibleError` (`too_small`), not `ElementNotFoundError`. When `find_one` raises `ElementNotFoundError` or `MultipleElementsError`, the `details` of the error hold `criteria`, `total` and `candidates`: for `multiple_elements` the matches, for `element_not_found` the visible elements whose text, resource id or description contains a given value (compared after Unicode NFKC normalization and case folding), or, if there are none, the clickable ones that are not disabled. The `criteria` in `details` use the JSON names (`text`, `resource_id`, `content_desc`), as in `uiprobe find --json`, although the Python parameter is `desc`. There are at most 20 candidates, and `total` is their full number. A candidate has the JSON form of an element plus `center`, `[x, y]`, which is left out when the element cannot be pressed (no visible part, too small, covered, or no press target). `Device(...)` and `devices(...)` raise `TypeError` for an argument of the wrong type and `ValueError` for a malformed address or adb path, before contacting the adb server. `find` and `find_one` raise `ValueError` when no criterion is given. `Screen.tap_point(element)` returns the center of the visible part, rounded down, as `(x, y)`; `find` reports the same point as `center`. It raises `ElementNotVisibleError` (`element_not_visible`, with `element`, `bounds` and `reason` in `details`) when the element has no visible part (`no_visible_part`), shows under 8 x 8 pixels (`too_small`, plus `visible_size`) or is covered (`covered`, plus `covered_by` and `point`) or has no press target (`no_target`, plus `point`): `hit_target` at the point must be the element or one of its descendants, so an element that is not meaningful (no text, description or hint, not clickable), for example one selected by its resource id inside a clickable row, is refused, naming the row; press the row instead. When `hit_target` is `None` (no meaningful element holds the point, possible only for an element that is not meaningful itself) the element is refused with `no_target`, because nothing at that point can receive a press.

`adbwire.adb.AdbClient` made directly takes an `adb_path` that is absolute and, on Windows, names an `.exe` file, else `ValueError`: code that passed an `adb.bat` or `adb.cmd` there has to name `adb.exe`, or pass what `adbwire.adb.find_adb` returns. It does not look for adb itself.

`Device.dump(*, details=True)` captures the screen. With `details=False` it skips the reads of `dumpsys window` and `getprop`, so `Screen.activity` and `Screen.api_level` are `None` (the JSON form then leaves out `app.activity` and `device.api_level`) and `Screen.screen_id`, which includes the activity, can differ from the id of a full dump of the same screen; a `details` that is not a bool raises `TypeError` before anything is sent; the display size (`wm size`) and everything that `find_one`, `tap_point` and `tap` check are still read, so those checks give the same results. `uidrive tap` and `uidrive swipe` with a selector use `details=False`; `uiprobe dump` and `uiprobe find` keep the default.

`uiprobe.__version__` is the version string, such as `0.1.0a1.dev0`, that `uiprobe --version` prints. Each package of the distribution (`uiprobe`, `stateset`, `uidrive`) has its own `__version__`, and each program prints the one of its own package.

A `Device` object can be reused for several actions: the device is chosen once, when the object is created. Later actions do not choose again, and without a pin they do not ask for the device list (`host:devices-l`) again either. A pinned `Device` asks for the list before each request, to check that its device is still there (see [What the pin does not see](#what-the-pin-does-not-see)).

`Device.screenshot()` captures the screen with `screencap -p`, sent through the binary-safe `exec:` service, and returns the PNG bytes unchanged. On a device with more than one display (a foldable), `screencap` prints a text warning before the image; uiprobe then reads `dumpsys display` once and finds the physical id of the display that is on (its viewport has `isActive=true` and its logical display block `mIsEnabled=true`): display 0 when the phone is open, the outer screen when it is folded, which is the display the screen read (`dump`) uses. Exactly one display must be on, and the viewport line and the logical display section must name the same digits-only id; then it captures again with `screencap -p -d ID`. Otherwise (none on, several on, a flag missing, the two places disagree) `ScreenshotFailedError` has `reason` `multiple_displays_unresolved` and nothing more is sent. A device with one display sends only `screencap -p`. It writes nothing, on the device or on this computer, and does not change the latest dump. The bytes are checked in memory first, without decoding them, as [Taking a screenshot](commands.md#taking-a-screenshot) lists: the PNG signature, a well-formed `IHDR` chunk (13 bytes of data, width and height from 1 to 2**31 - 1, a bit depth that the color type allows, standard methods), chunks that fit in the data, the placement of `PLTE` and `IDAT`, and an empty `IEND` chunk at the end; checksums (except the fixed one of `IEND`) and pixels are not checked. Empty output, a cut-off image or other data raises `ScreenshotFailedError` (`screenshot_failed`, exit code 16), whose message says that the screen may forbid screenshots (for example a private browser tab) and that its structure can still be dumped; `details` hold `reason` (`empty` or `invalid`) and `bytes`. A screen that forbids screenshots gives empty output on older Android, but a mostly black image on newer Android; that is a valid PNG and is returned. `Device.display_for_image(width, height)` returns the display size that `dump` reports (from `wm size`), turned to the orientation of an image of that size, or `None` when `wm size` cannot be read. To save an image, open a new file in create-only mode (`open(path, "xb")`) so that nothing is overwritten; `uiprobe screenshot` does this and its checks are in [Taking a screenshot](commands.md#taking-a-screenshot).

```python
from uiprobe import Device, ScreenshotFailedError

device = Device()
try:
    png = device.screenshot()
except ScreenshotFailedError as error:
    print(error.message)  # the structure can still be dumped
else:
    with open("screen.png", "xb") as file:  # "xb" fails when the file exists
        file.write(png)
```

`Device.foreground()` returns the package of the app in front and `Device.focused_window()` the window with input focus, with its owner (`None` when unknown); `stateset.Device.launch` and `uicrawl` use them. On a device with one display, `foreground()` reads `mFocusedApp` in `dumpsys window` (and only when that says nothing, the resumed activity in `dumpsys activity activities`), and `focused_window()` reads `mCurrentFocus` in `dumpsys window` and the window's owner in `dumpsys window windows`. A `dumpsys window` output with more than one display header line (`Display:` then `mDisplayId`, in any spacing), or with any line holding `mTopFocusedDisplayId` that is not exactly `mTopFocusedDisplayId=0` (an unusual focused-display line), is read as one with several displays (a foldable with a cover screen), where each display has its own `mCurrentFocus` and `mFocusedApp`. Then every `mTopFocusedDisplayId` line, in any spacing, must be exactly `mTopFocusedDisplayId=0` (display 0 has the focus), else both are unknown. `foreground()` does not use `mFocusedApp`: it reads `dumpsys activity activities`, where every line naming `topResumedActivity`, `mResumedActivity` or `ResumedActivity` (in any spacing) must have the exact shape, both a `topResumedActivity` and a `ResumedActivity` line must be there, and all must name the same activity, else unknown. `focused_window()` accepts only the shape seen on a two-display phone: as many lines naming `mCurrentFocus` (in any spacing) as display header lines, all but one exactly `mCurrentFocus=null`, that one an exact `mCurrentFocus=Window{...}`, and that window's block in `dumpsys window windows` showing it on display 0 (`mDisplayId=0` on the line below its header); anything else, such as no focus, focus on both screens or focus on the cover screen only, is unknown. Each line may end with one CR. This reading is best effort against window titles: an app can put line breaks in a title and forge lines, and while no display has a focused window, a title that forges a display header and a focus line together is read as the focus. `focused_window()` decides between the two readings once, from its first `dumpsys window`, and gives `None` when a later read of the same call disagrees (the second full dump, or a `dumpsys window windows` that shows several displays). On several displays the lines of `dumpsys window windows` too lose at most one CR before each LF. Accepted limits of this reading, besides the forged pair above: if `dumpsys activity activities` has no genuine resumed line, a window title can supply agreeing `topResumedActivity` and `ResumedActivity` lines, and the foreground becomes that package (on one display the same holds when no genuine `mFocusedApp` line is there, as before); and a focused window whose title changes between the focus read and the owner read can have title text with line breaks taken as its owner lines, so the focus is given to another package and uid. While a foldable is being opened or closed, the foreground can be misread if the focus moves between the window read and the activity read. Window titles can also move the reading the other way: a line break in a title can split a window block's header from its `mDisplayId=` line (that window then counts on no display), and a title that imitates a second window block on a single display makes uiprobe take the device for one with several displays, so more of these answers are unknown. Limits: while another display has the focus (a closed foldable using its cover screen), both are unknown, so `launch` fails with `not_in_front` (its message then adds that another display, perhaps the cover screen, has the focus, when every `mTopFocusedDisplayId` line is exact and names the same display other than 0). That `topResumedActivity` and `ResumedActivity` are printed once for the whole device was seen on one capture only (SM-F776B, Android 17, phone open), where `mFocusedApp` appeared once per display. An output with no display header line, or one, and no `mTopFocusedDisplayId` line or only exact `mTopFocusedDisplayId=0` lines (as single-display emulators print: API 24 has no such line, API 37 has it) reads as before.

Failures that involve the device or the adb server raise a subclass of `uiprobe.UiprobeError`.

### What the pin does not see

A pinned `Device` sends every request to the transport number of its device. Before each one it checks that the adb server still lists that number with the same serial. When the adb server gave the device a new number, a read first proves the device by its identity (the serial number, the build fingerprint and the boot id) and then follows it. An input, an app start or stop and a vibration never follow by themselves: they are refused until a read has proven the device again. One request that changes the device can follow: the removal of the clipboard helper's file after a paste. Like a read, it proves the device first, and its command compares the boot id once more on the device before it removes anything. The limits:

- The identity is read again only after something happened: a request failed, or the number was gone or offline. When another device took over both the serial and the number, and no request failed and no check saw the number missing in between, the next request goes to that device, an input included. If you cannot accept this, call `Device.check_pin(emulator=False)` right before you send: it reads the identity, compares it with the pinned one and raises when they differ. Only the instant between that check and the request then stays open.
- Emulators made from the same image have the same serial number and build, and only the boot id tells them apart. When the boot id cannot be read (`Device.can_repin` is `False`), another emulator of the same image behind the same serial and number is not told apart, and a new number or a failed request ends the pin: no later request reaches a device. A call then raises `DeviceNotFoundError`, except a read that gives `None` when it fails, such as `api_level()` and `display_for_image()`: it gives `None`.
- Do not use one `Device` from several threads. A request of another thread that fails can move the pin between the check of a send and the send, so an input can go out on a proof that is no longer current. This holds for `tap()`, `swipe()`, `key()`, `type_text()`, `launch()` and `vibrate()`, pinned or not.
- A `Device` that was interrupted in the middle of a request (Ctrl+C) is to be made anew, not used again.

## Old names

Before release, the tools were split into packages of their own, with no compatibility layer: each name below now raises `ImportError` or `AttributeError` at its old place. Use the new name instead; a name whose new name is none has no successor: `uiprobe.cli.output` was private, and the exit code of an error and its JSON object are made by each command line from the error's `code` (see [Output](output.md)), so the errors no longer carry `exit_code` or `to_dict()`. `uiprobe.UiprobeError` is the same class as `adbwire.errors.AdbwireError`, so `except uiprobe.UiprobeError` catches what it caught before. `uiprobe.Device` reads only; a device that also sends is `uidrive.Device` (input), `stateset.Device` (app start and stop, vibration) or `uicrawl.Device` (both). The new names that start with `uicrawl` are in [its own distribution](https://github.com/NekoBend/uicrawl), which has to be installed for them.

| Old name | New name |
| --- | --- |
| `uiprobe.Device.tap` | `uidrive.Device.tap` |
| `uiprobe.Device.swipe` | `uidrive.Device.swipe` |
| `uiprobe.Device.scroll` | `uidrive.Device.scroll` |
| `uiprobe.Device.scroll_display` | `uidrive.Device.scroll_display` |
| `uiprobe.Device.key` | `uidrive.Device.key` |
| `uiprobe.Device.type_text` | `uidrive.Device.type_text` |
| `uiprobe.Device.paste_text` | `uidrive.Device.paste_text` |
| `uiprobe.Device.launch` | `stateset.Device.launch` |
| `uiprobe.Device.stop_app` | `stateset.Device.stop_app` |
| `uiprobe.Device.vibrate` | `stateset.Device.vibrate` |
| `uiprobe.crawl_run` | `uicrawl.crawl_run` |
| `uiprobe.CrawlResult` | `uicrawl.CrawlResult` |
| `uiprobe.Progress` | `uicrawl.Progress` |
| `uiprobe.Policy` | `uicrawl.Policy` |
| `uiprobe.Preview` | `uicrawl.Preview` |
| `uiprobe.preview` | `uicrawl.preview` |
| `uiprobe.NotEmulatorError` | `uicrawl.NotEmulatorError` |
| `uiprobe.InputFailedError` | `uidrive.InputFailedError` |
| `uiprobe.errors.InputFailedError` | `uidrive.InputFailedError` |
| `uiprobe.errors.NotEmulatorError` | `uicrawl.NotEmulatorError` |
| `uiprobe.crawl` | `uicrawl.crawl` |
| `uiprobe.crawl.actions` | `uicrawl.crawl.actions` |
| `uiprobe.crawl.engine` | `uicrawl.crawl.engine` |
| `uiprobe.crawl.prints` | `uicrawl.crawl.prints` |
| `uiprobe.crawl.rowpart` | `uicrawl.crawl.rowpart` |
| `uiprobe.crawl_driver` | `uicrawl.crawl_driver` |
| `uiprobe.crawl_driver.constants` | `uicrawl.crawl_driver.constants` |
| `uiprobe.crawl_driver.driver` | `uicrawl.crawl_driver.driver` |
| `uiprobe.crawl_driver.gate` | `uicrawl.crawl_driver.gate` |
| `uiprobe.crawl_driver.helpers` | `uicrawl.crawl_driver.helpers` |
| `uiprobe.crawl_driver.loop` | `uicrawl.crawl_driver.loop` |
| `uiprobe.crawl_driver.observe` | `uicrawl.crawl_driver.observe` |
| `uiprobe.crawl_driver.person` | `uicrawl.crawl_driver.person` |
| `uiprobe.crawl_driver.run` | `uicrawl.crawl_driver.run` |
| `uiprobe.crawl_driver.send` | `uicrawl.crawl_driver.send` |
| `uiprobe.crawl_driver.state` | `uicrawl.crawl_driver.state` |
| `uiprobe.guards` | `uicrawl.guards` |
| `uiprobe.guards.constants` | `uicrawl.guards.constants` |
| `uiprobe.guards.judge` | `uicrawl.guards.judge` |
| `uiprobe.guards.matching` | `uicrawl.guards.matching` |
| `uiprobe.guards.policy` | `uicrawl.guards.policy` |
| `uiprobe.guards.scroll` | `uicrawl.guards.scroll` |
| `uiprobe.guards.switchrows` | `uicrawl.guards.switchrows` |
| `uiprobe.guards.tree` | `uicrawl.guards.tree` |
| `uiprobe.guards.words` | `uicrawl.guards.words` |
| `uiprobe.crawl_preview` | `uicrawl.crawl_preview` |
| `uiprobe.crawl_tree` | `uicrawl.crawl_tree` |
| `uiprobe.also_target` | `uicrawl.also_target` |
| `uiprobe.runlog` | `uicrawl.runlog` |
| `uiprobe.settings` | `uicrawl.settings` |
| `uiprobe.htmlfile` | `uicrawl.htmlfile` |
| `uiprobe.desktop` | `uicrawl.desktop` |
| `uiprobe.device.input` | `uidrive.input` |
| `uiprobe.device.gestures` | `uidrive.gestures` |
| `uiprobe.device.keys` | `uidrive.keys` |
| `uiprobe.device.text` | `uidrive.text` |
| `uiprobe.device.clipboard` | `uidrive.clipboard` |
| `uiprobe.device.sendstate` | `uidrive.sendstate` |
| `uiprobe.device.apps` | `stateset.apps` |
| `uiprobe.device.launch` | `stateset.launch` |
| `uiprobe.device.vibrate` | `stateset.vibrate` |
| `uiprobe.clipjar` | `adbguest.clipjar` |
| `uiprobe.adb` | `adbwire.adb` |
| `uiprobe._json` | `adbwire._json` |
| `uiprobe.packagename` | `adbwire.packagename` |
| `uiprobe.device.pin` | `adbwire.pin` |
| `uiprobe.device.select` | `adbwire.select` |
| `uiprobe.device.state` | `adbwire.state` |
| `uiprobe.device.failure` | `adbwire.failure` |
| `uiprobe.cli.output` | none |
| `uiprobe.cli.uidrive_main` | `uidrive.cli.main` |
| `uiprobe.cli.stateset_main` | `stateset.cli.main` |
| `uiprobe.cli.uicrawl_main` | `uicrawl.cli.main` |
| `uiprobe.UiprobeError.exit_code` | none |
| `uiprobe.UiprobeError.to_dict` | none |
| `uiprobe.errors.ERROR_SCHEMA` | none |
| `uiprobe.errors.USAGE_ERROR` | none |
| `uiprobe.errors.INTERRUPTED` | none |
| `uiprobe.errors.INTERNAL_ERROR` | none |
| `adbwire.errors.UiprobeError` | `adbwire.errors.AdbwireError` |
| `adbwire.errors.ERROR_SCHEMA` | none |
| `uiprobe.cli.crawl_dry` | `uicrawl.cli.crawl_dry` |
| `uiprobe.cli.crawl_press` | `uicrawl.cli.crawl_press` |
| `uiprobe.cli.tree` | `uicrawl.cli.tree` |
| `uiprobe.cli.tree_html` | `uicrawl.cli.tree_html` |
| `uiprobe.cli.tree_texts` | `uicrawl.cli.tree_texts` |
| `uiprobe.settings.DEVICE_WIDE_KEYS` | `uidrive.DEVICE_WIDE_KEYS` |
| `uiprobe.settings.DEVICE_WIDE_KEY_PREFIXES` | `uidrive.DEVICE_WIDE_KEY_PREFIXES` |
| `uiprobe.adb.UiprobeError` | `uiprobe.UiprobeError` |
| `uiprobe.device.pin.UiprobeError` | `uiprobe.UiprobeError` |
| `uiprobe.device.select.UiprobeError` | `uiprobe.UiprobeError` |
| `adbwire.adb.UiprobeError` | `adbwire.errors.AdbwireError` |
| `adbwire.pin.UiprobeError` | `adbwire.errors.AdbwireError` |
| `adbwire.select.UiprobeError` | `adbwire.errors.AdbwireError` |
| `uiprobe.device.AdbClient` | `adbwire.adb.AdbClient` |
| `uiprobe.device.AdbError` | `uiprobe.AdbError` |
| `uiprobe.device.AdbServerUnavailableError` | `uiprobe.AdbServerUnavailableError` |
| `uiprobe.device.ascii_int` | `adbwire.adb.ascii_int` |
| `uiprobe.device.Bounds` | `uiprobe.Bounds` |
| `uiprobe.device.check_package` | `adbwire.packagename.check_package` |
| `uiprobe.device.check_png` | `uiprobe.pngfile.check_png` |
| `uiprobe.device.CLEANUP_CLEAR_TIMEOUT` | `stateset.clipboard.CLEANUP_CLEAR_TIMEOUT` |
| `uiprobe.device.CLIPBOARD_TEXT_LIMIT` | `uidrive.CLIPBOARD_TEXT_LIMIT` |
| `uiprobe.device.DEFAULT_LAUNCH_TIMEOUT` | `stateset.apps.DEFAULT_LAUNCH_TIMEOUT` |
| `uiprobe.device.DEFAULT_PRESS_MS` | `uidrive.gestures.DEFAULT_PRESS_MS` |
| `uiprobe.device.DEFAULT_SWIPE_MS` | `uidrive.gestures.DEFAULT_SWIPE_MS` |
| `uiprobe.device.DEFAULT_VIBRATE_MS` | `stateset.DEFAULT_VIBRATE_MS` |
| `uiprobe.device.DEVICE_WIDE_KEY_PREFIXES` | `uidrive.DEVICE_WIDE_KEY_PREFIXES` |
| `uiprobe.device.DEVICE_WIDE_KEYS` | `uidrive.DEVICE_WIDE_KEYS` |
| `uiprobe.device.DeviceIdentity` | `adbwire.select.DeviceIdentity` |
| `uiprobe.device.DeviceInfo` | `uiprobe.DeviceInfo` |
| `uiprobe.device.DeviceNotFoundError` | `uiprobe.DeviceNotFoundError` |
| `uiprobe.device.DeviceOfflineError` | `uiprobe.DeviceOfflineError` |
| `uiprobe.device.DeviceUnauthorizedError` | `uiprobe.DeviceUnauthorizedError` |
| `uiprobe.device.diagnose_tap_window` | `uiprobe.windowdiag.diagnose_tap_window` |
| `uiprobe.device.displays_seen` | `uiprobe.device.focus.displays_seen` |
| `uiprobe.device.DisplaySizeUnknownError` | `uidrive.DisplaySizeUnknownError` |
| `uiprobe.device.DUMP_DIRECTORY` | `uiprobe.device.reads.DUMP_DIRECTORY` |
| `uiprobe.device.DUMP_MESSAGE_LIMIT` | `uiprobe.device.reads.DUMP_MESSAGE_LIMIT` |
| `uiprobe.device.DUMP_REASON_LIMIT` | `uiprobe.device.reads.DUMP_REASON_LIMIT` |
| `uiprobe.device.DUMP_TIMEOUT` | `uiprobe.device.reads.DUMP_TIMEOUT` |
| `uiprobe.device.DumpError` | `uiprobe.DumpError` |
| `uiprobe.device.EDIT_TEXT` | `uidrive.clipboard.EDIT_TEXT` |
| `uiprobe.device.Element` | `uiprobe.Element` |
| `uiprobe.device.EXIT_MARKER` | `adbwire.failure.EXIT_MARKER` |
| `uiprobe.device.find_adb` | `adbwire.adb.find_adb` |
| `uiprobe.device.FIXED_DEVICE_KEYS` | `uidrive.FIXED_DEVICE_KEYS` |
| `uiprobe.device.fixed_failure` | `uidrive.clipboard.fixed_failure` |
| `uiprobe.device.FocusedWindow` | `uiprobe.device.focus.FocusedWindow` |
| `uiprobe.device.forget_displays` | `uiprobe.device.focus.forget_displays` |
| `uiprobe.device.HELPER_CLEAR_TIMEOUT` | `stateset.clipboard.HELPER_CLEAR_TIMEOUT` |
| `uiprobe.device.HELPER_COMMAND` | `stateset.clipboard.HELPER_COMMAND` |
| `uiprobe.device.HELPER_START_TIMEOUT` | `stateset.clipboard.HELPER_START_TIMEOUT` |
| `uiprobe.device.IDENTITY_COMMAND` | `adbwire.select.IDENTITY_COMMAND` |
| `uiprobe.device.InputFailedError` | `uidrive.InputFailedError` |
| `uiprobe.device.InputWindow` | `uiprobe.inputwindows.InputWindow` |
| `uiprobe.device.JAR_MAY_REMAIN` | `stateset.clipboard.JAR_MAY_REMAIN` |
| `uiprobe.device.KEY_AFTER_DUMP` | `uidrive.clipboard.KEY_AFTER_DUMP` |
| `uiprobe.device.KEY_ALIASES` | `uidrive.KEY_ALIASES` |
| `uiprobe.device.KNOWN_HELPER_ERRORS` | `stateset.clipboard.KNOWN_HELPER_ERRORS` |
| `uiprobe.device.LAUNCH_POLL_INTERVAL` | `stateset.apps.LAUNCH_POLL_INTERVAL` |
| `uiprobe.device.LAUNCHER_CATEGORY` | `uiprobe.device.screen.LAUNCHER_CATEGORY` |
| `uiprobe.device.LaunchFailedError` | `uiprobe.LaunchFailedError` |
| `uiprobe.device.LONG_PRESS_MS` | `uidrive.gestures.LONG_PRESS_MS` |
| `uiprobe.device.MAIN_ACTION` | `stateset.apps.MAIN_ACTION` |
| `uiprobe.device.MAX_HELPER_NOISE` | `stateset.clipboard.MAX_HELPER_NOISE` |
| `uiprobe.device.MAX_LAUNCH_TIMEOUT` | `stateset.launch.MAX_LAUNCH_TIMEOUT` |
| `uiprobe.device.MAX_PACKAGE_LENGTH` | `adbwire.packagename.MAX_PACKAGE_LENGTH` |
| `uiprobe.device.MAX_PRESS_MS` | `uidrive.gestures.MAX_PRESS_MS` |
| `uiprobe.device.MAX_RECONNECTS` | `adbwire.pin.MAX_RECONNECTS` |
| `uiprobe.device.MAX_REPINS` | `adbwire.pin.MAX_REPINS` |
| `uiprobe.device.MAX_VIBRATE_MS` | `stateset.MAX_VIBRATE_MS` |
| `uiprobe.device.MAX_WHEEL_AMOUNT` | `uidrive.gestures.MAX_WHEEL_AMOUNT` |
| `uiprobe.device.MIN_VIBRATE_API` | `stateset.MIN_VIBRATE_API` |
| `uiprobe.device.MultipleDevicesError` | `uiprobe.MultipleDevicesError` |
| `uiprobe.device.OFFLINE_STATE` | `adbwire.select.OFFLINE_STATE` |
| `uiprobe.device.PACKAGE_PATTERN` | `adbwire.packagename.PACKAGE_PATTERN` |
| `uiprobe.device.PackageUid` | `uiprobe.packageuid.PackageUid` |
| `uiprobe.device.parse_package_uid` | `uiprobe.packageuid.parse_package_uid` |
| `uiprobe.device.parse_uiautomator_dump` | `uiprobe.model.parse_uiautomator_dump` |
| `uiprobe.device.PASTE_KEY` | `uidrive.clipboard.PASTE_KEY` |
| `uiprobe.device.PASTE_WINDOW` | `uidrive.PASTE_WINDOW` |
| `uiprobe.device.PasteInterrupted` | `uidrive.PasteInterrupted` |
| `uiprobe.device.PasteResult` | `uidrive.PasteResult` |
| `uiprobe.device.PIN_NOT_PROVEN` | `adbwire.select.PIN_NOT_PROVEN` |
| `uiprobe.device.PIN_WAIT_STOPPED` | `adbwire.pin.PIN_WAIT_STOPPED` |
| `uiprobe.device.quote_args` | `adbwire.adb.quote_args` |
| `uiprobe.device.read_window_at` | `uiprobe.inputwindows.read_window_at` |
| `uiprobe.device.READY_STATE` | `adbwire.select.READY_STATE` |
| `uiprobe.device.RefusedKeys` | `uidrive.RefusedKeys` |
| `uiprobe.device.REPIN_POLL` | `adbwire.pin.REPIN_POLL` |
| `uiprobe.device.REPIN_WAIT` | `adbwire.pin.REPIN_WAIT` |
| `uiprobe.device.resolve_server_address` | `adbwire.adb.resolve_server_address` |
| `uiprobe.device.ROUTE_LIMIT` | `uidrive.ROUTE_LIMIT` |
| `uiprobe.device.Screen` | `uiprobe.Screen` |
| `uiprobe.device.SCREENSHOT_TIMEOUT` | `uiprobe.device.screen.SCREENSHOT_TIMEOUT` |
| `uiprobe.device.ScreenshotFailedError` | `uiprobe.ScreenshotFailedError` |
| `uiprobe.device.SCROLL_EDGE_PERCENT` | `uidrive.gestures.SCROLL_EDGE_PERCENT` |
| `uiprobe.device.SCROLL_INSET_PERCENT` | `uidrive.gestures.SCROLL_INSET_PERCENT` |
| `uiprobe.device.SEND_STOPPED` | `adbwire.pin.SEND_STOPPED` |
| `uiprobe.device.shorten_activity` | `uiprobe.model.shorten_activity` |
| `uiprobe.device.start_blocked_by_environment` | `adbwire.adb.start_blocked_by_environment` |
| `uiprobe.device.START_MIN_WAIT` | `stateset.START_MIN_WAIT` |
| `uiprobe.device.SYSTEM_PACKAGE` | `stateset.launch.SYSTEM_PACKAGE` |
| `uiprobe.device.SYSTEM_UI_PACKAGES` | `uidrive.SYSTEM_UI_PACKAGES` |
| `uiprobe.device.TapWindowDiagnosis` | `uiprobe.windowdiag.TapWindowDiagnosis` |
| `uiprobe.device.TextNotTypedError` | `uidrive.TextNotTypedError` |
| `uiprobe.device.TYPE_PIECE_SIZE` | `uidrive.TYPE_PIECE_SIZE` |
| `uiprobe.device.UiprobeError` | `uiprobe.UiprobeError` |
| `uiprobe.device.VibrateResult` | `stateset.VibrateResult` |
