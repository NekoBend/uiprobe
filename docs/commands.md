# Commands

These are the commands of `uiprobe`, which only read: `devices`, `dump`, `screenshot`, `find` and `diagnose`. The other tools have their own pages: [uidrive](uidrive/commands.md) (`tap`, `swipe`, `key`, `type`), [stateset](stateset/commands.md) (`launch`, `vibrate`) and [uicrawl](uicrawl/commands.md) (`crawl`, `init`, `tree`; the crawl has its own page, [Crawling an app](uicrawl/crawl.md)). [Options](#options) and [environment variables](#environment-variables), shared by every tool, are at the end of this page.

## Commands that moved

`uiprobe tap`, `swipe`, `key` and `type` moved to `uidrive`, `uiprobe launch` and `vibrate` to `stateset`, and `uiprobe crawl`, `init` and `tree` to `uicrawl`. Until the first release, `uiprobe` still knows these words and answers each with one line on stderr and exit code 2, for example `uiprobe: error: "uiprobe tap" moved to "uidrive tap"`; with `--json`, the error object has the code `usage_error` and `details.moved_to` (`"uidrive tap"`). Only the command word is read: the arguments are not parsed or shown (also with `--help`), and nothing is sent.

## Listing devices

List the devices the adb server knows:

```console
$ uiprobe devices
SERIAL            STATE         MODEL
emulator-5554     device        sdk_gphone64_x86_64
0123456789ABCDEF  unauthorized
```

## Dumping a screen

Print the screen that is showing on the device as a tree:

`dump` prints to the terminal and is not a run folder: it keeps every text, the text of password fields included. The same holds for the text a dry run (`uicrawl crawl PACKAGE`) prints. Only the records of a pressing crawl hide texts (see [What is recorded of a screen's texts](uicrawl/run-folder.md#what-is-recorded-of-a-screens-texts)).

```console
$ uiprobe -s emulator-5554 dump
com.example.shop/.LoginActivity  (s-23512491bbaf)
e1 FrameLayout
├ e2 TextView "ようこそ"
├ e3 EditText id=email hint="メールアドレス" [tap]
└ e4 Button "ログイン" id=login [tap] [disabled]
  └ e5 ImageView id=icon desc="lock"
```

Add `--json` to get JSON instead of text (`uiprobe dump --json`).

When `uiautomator dump` fails (exit 11, `dump_failed`), the device usually prints why, for example `ERROR: could not get idle state.` (the screen never settles) or `null root node returned by UiTestAutomationBridge.`. uiprobe shows that text at the end of the error message: `uiautomator dump failed (the device said: could not get idle state.)`. The text is the device's own output of the same dump command; nothing extra is sent. It is cleaned before it is shown: control and escape characters are removed, runs of white space become one space, a leading `ERROR:` is dropped and it is cut to 200 characters. If nothing printable is left, or the dump timed out, the message stays `uiautomator dump failed`. A crawl does not write this text into its run folder (see [Crawling an app](uicrawl/crawl.md)). The text comes from the device and can name things on it, such as a package or a path; it is shown in the message and in `details.device_reason` of `--json`, so check it before sharing an error output.

### Short view with `--brief`

A real screen is mostly containers with no text, so the full tree can run to over a hundred lines. `uiprobe dump --brief` prints a shorter text view. It is opt-in: `uiprobe dump` without it prints the full tree as before.

A small screen of 11 elements (the full tree is 12 lines with its header line) shows in 6 lines:

```console
$ uiprobe -s emulator-5554 dump --brief
com.example.settings/.Settings  (s-06d03764c6a8)
e2 ImageButton [tap]
e3 TextView "Settings"
e4 ScrollView [scroll]
├ e5 LinearLayout labels="Network & internet Mobile, Wi-Fi, hotspot" [tap]
└ e9 LinearLayout labels="Battery 100%" [tap]
```

- The header line is kept. Of the elements, only these are kept: those with text, a content description or a hint, and those that carry a `[tap]` or `[scroll]` mark. Everything else is dropped, for example a container or an icon with no label that cannot be pressed. A pressable icon with no label is still listed, with its `[tap]`.
- The element numbers are those of the same capture, so `e5` is the same element in the full view and in the brief view of one capture. Numbers of dropped elements are missing, so there are gaps. Element numbers identify elements within one capture only and may change on the next dump; they are not selectors (`tap --id` takes a resource id).
- Indentation follows the parent and child relation among the kept elements only: an element is shown under its nearest kept ancestor, and a kept element with no kept ancestor starts at the left edge. The dropped elements in between add no indentation.
- A pressable (`[tap]`) element with no text, description or hint of its own is folded into one line when it has labeled descendants and none of them carries a mark such as `[tap]`, `[scroll]` or `[checked]`. Each descendant gives its text, else its content description, else its hint, taking the first of the three that is not blank once spaces at both ends are removed. These labels are joined by one space in document order and written as `labels="..."`. A descendant that gave a label is not listed on its own line; one that gave none (all its fields blank) stays listed if the brief view keeps it anyway (for example because it has a `[tap]` mark). A settings row with a title and a summary shows as one line this way. The fold does not go into a nested `[tap]` or `[scroll]` element: that element and its subtree keep their own labels, and a nested pressable element may fold its own labels the same way. A row is not folded when it has a label itself, when no descendant gives a label, or when a labeled descendant that the fold visits carries a mark; the row and that descendant are listed as usual.
- A folded label is at most 60 characters, counted before escaping. A longer label is cut and ends with `...`, which counts in the 60; spaces left at the cut are removed, so a cut label can be a little shorter than 60. Text is then escaped as in the full view, so a line break or control character shows as `\n` or `\u202e` and the printed value can be longer than 60 characters.
- `--brief` cannot be used with `--json`, because the JSON stays complete. The command exits with 2 (`usage_error`) and sends nothing to the device. `find`, `tap` and the other commands are not affected.

## Taking a screenshot

Save the screen that is showing on the device as a PNG file:

```console
$ uiprobe -s emulator-5554 screenshot -o login.png
saved login.png (1080x2400, 84213 bytes)
```

`-o PATH` is required and names a new file. The file is created and never replaced: if a file, a link (also one whose target is missing) or a folder exists at `PATH`, the command exits with 2 (a usage error) before it asks the device for anything, and the existing item is left untouched. The folder of `PATH` must exist. `PATH` is written as you typed it, in the output too; on Windows a path such as `shots\login.png` or `C:\shots\login.png` works as usual, but a colon after the drive (`login.png:extra`, which names a stream inside a file) is a usage error, because creating a stream changes the file it belongs to (a path in the `\\?\GLOBALROOT\GLOBAL??\C:\...` form is refused too; give it with its drive letter). On Linux or macOS a colon is an ordinary character and is not refused; an NTFS drive mounted there with its streams turned on (NTFS-3G with `streams_interface=windows`, for example) still reads it as a stream, so do not write to such a drive. If uiprobe cannot tell whether something is at `PATH` (access to a folder above it is denied, for example), the command exits with 1 (`file_error`, `details.created` false) before it asks the device, and creates nothing.

The file is then opened create-only, so an item that appears at `PATH` while the screenshot is taken is still left untouched (the same usage error). Two limits remain: on Windows a link made at `PATH` in the instant between the check and the creation is followed (as for `uicrawl init`), and on every system a link or junction in a folder above `PATH` decides where the file goes. Use a folder that other programs cannot change while the command runs.

The screenshot is taken with exactly this command, through the binary-safe `exec:` service, and the bytes are saved as they come:

```sh
screencap -p
```

On a device with more than one display (a foldable), `screencap` prints a warning in text before the image. uiprobe then reads `dumpsys display` once and takes the screenshot again with `screencap -p -d ID`, where ID is the physical id of the display that is on, which is the one `uiprobe dump` reads. If exactly one display cannot be found to be on, or the second image is not a PNG, the command fails with exit 16 and nothing is saved. A closed foldable whose outer screen is off is one such case (no display is on); turn the screen on and run the command again.

With `--json` uiprobe also asks for `wm size`, after the screenshot and before the file is made, for the optional `display` field; when that cannot be read the field is left out and the command still succeeds.

When `screencap` showed the several-displays warning above and the display that is on is not display 0 (a closed foldable), the `--json` result also has `display_on`: the image's own width and height, in pixels. `display` stays what it is everywhere else, the size from `wm size` (an override set with `wm size`, if any, comes first), which on a closed foldable is the inner screen's size and not the lit display's. In every other case `display_on` is absent.

On a closed foldable, `uiprobe dump --json` likewise reports as `display` the size from `wm size` (the inner screen's), or the extent of the dumped windows when `wm size` cannot be read, while its elements are the outer screen's; `dumpsys display` shows the outer size.

The image is checked in memory before the file is made, without decoding it: it must start with the PNG signature; its first chunk must be a well-formed header (`IHDR`) with a width and a height above 0, a bit depth that its color type allows, and standard compression, filter and interlace methods; every chunk must have a length that fits in the data and a four-letter type; there must be no second header; a palette (`PLTE`, 1 to 256 colors) may appear once, before the image data, is required for a palette image and refused for a gray one; the image data chunks (`IDAT`) must form one unbroken run; and an empty closing `IEND` chunk must end the data. Checksums (except the fixed one of `IEND`), the order and contents of other chunks, and the pixels are not checked. Empty output, a cut-off image or data that fails these checks exits with 16 (`screenshot_failed`) and makes no file. An app can forbid screenshots of a screen, for example a private browser tab: on older Android (an emulator at API 24, for example) `screencap` then gives empty output, so the command fails, but `uiprobe dump` still returns the structure of that screen. On newer Android (API 36, for example) such a screen gives a mostly black image instead. That is a valid PNG, so it is saved like any other; look at the image before you rely on it.

If the file was created but writing it failed (a full disk, for example), the partial file stays where it is and the error (exit 1, `file_error`) names it; uiprobe never deletes it. If the file could not be created at all (the folder is missing, access is denied, or Windows refuses the name), the error names the path and no file exists. Ctrl+C while the file is written exits with 130 (`interrupted`) and names the file, which stays and may be incomplete. A Ctrl+C at another instant (inside the creation itself, right after it before writing starts, or after the file is complete while the result is printed) may only say "interrupted" and can leave a partial or a complete file.

With `--json` the result is a `uiprobe.screenshot/1` document, see [Output formats](output.md). A screenshot can contain personal data, like a dump; see [Safety](safety.md#personal-data-in-dumps).

## Finding elements

`uiprobe find` lists the elements of the current screen that match all the criteria you give. At least one is needed:

| Option | Matches |
| --- | --- |
| `--text TEXT` | The element's text. Spaces and line breaks at both ends are ignored on both sides, because some Android versions put a line break in front of a text. The text is first compared literally. Only when that finds nothing is it compared again with invisible characters ignored on both sides, so `Wi-Fi` matches a label written with a zero-width space inside when no label reads exactly `Wi-Fi` (a literal match is never joined by one that needs the second reading, and a text that is empty without these characters is only compared literally; the output shows the label as the device has it). The invisible characters are: zero-width space, zero-width non-joiner, zero-width joiner, word joiner, byte order mark (U+FEFF), soft hyphen, the left-to-right and right-to-left marks, the bidi embedding and override controls (U+202A to U+202E) and the bidi isolates (U+2066 to U+2069). No other character is ignored (a no-break space or an ideographic space is not). Otherwise the text must be equal. |
| `--id ID` | The resource id, equal to the full id (`com.example.shop:id/login`) or to the part after `:id/` (`login`). |
| `--desc DESC` | The content description, equal. |

```console
$ uiprobe find --text "ログイン"
1 element matches  (s-23512491bbaf)
e4 Button "ログイン" id=login [tap] [disabled] center=540,1860
```

Only visible elements count. The visible part of an element is its bounds cut to the display, and the element is visible only when that part is at least 8 pixels wide and at least 8 pixels high (`MIN_VISIBLE_PX`). An element whose width or height is zero, whose bounds are the wrong way round (as in `[80,623][203,616]`, seen on API 36), that lies entirely off the display, or of which only a thinner sliver shows (a list row with 2 pixels at the bottom edge, a WebView field scrolled out of view of which Android reports a thin strip) is not visible and never matches. `center` is the middle of the visible part, rounded down; it is the point a tap would use.

`find` still lists an element that is covered, or that has nothing to press at its `center`, but without a `center`, because `tap` refuses it. An element is covered when the topmost meaningful element (of any size) at its `center` is neither the element nor one of its descendants (see [Tapping](uidrive/commands.md#tapping)).

Finding nothing is not an error: the command prints `0 elements match` followed by the screen id and exits with 0. With `--json` it prints a `uiprobe.find/1` object (see [Output formats](output.md)) with an empty `elements` list. At most 20 elements are listed; `total` in the JSON says how many matched.

If you do not know the exact words, `find_one` in [Python](python.md) suggests candidates when nothing or several elements match.

uiprobe uses the device given with `-s`, else the one named in `ANDROID_SERIAL`, else the only ready device. If no device is named and more than one is ready, uiprobe stops with an error and asks you to choose.

## Diagnosing the tap window check

`uiprobe diagnose tap-window` tells why the crawl's tap window check (see [Crawling from Python](uicrawl/python.md#crawling-from-python-alpha)) cannot read a device, in a report you can share: by default it holds no text or number of the device's output at all, only what uiprobe's reader concluded and lengths. Use it when `uicrawl crawl --press` refuses taps with `cover_unknown` and the run folder's end line has `details.rule`: a rule identifies a refusal of the window list reader. Each end line has its own `details`; the crawl's note at the end of the run looks at the run's first `cover_unknown` only, and suggests this command when that one has a rule. In a run folder written by this version, a `cover_unknown` without `details.rule` was not made by the reader (older versions record no rule at all, so there it says nothing): either an earlier check of the gate refused (such as `rotation` from the gate's own dump, or `target_uid`), or the list read and the point check refused later (`no_window`, `portal`); this command can then rightly say `readable`.

```console
$ uiprobe -s SERIAL diagnose tap-window
uiprobe diagnose tap-window: this output contains no device serial, app or window names, coordinates, accounts or network values; it read: dumpsys input
result: not readable: line_format, rule unknown_flag at line 26 of the dispatcher part
the display's list: its Display section, 3 windows read, the check refused here
lines (number, kind, length):
  24 window_row 351
  25 transform 34
> 26 window_row 357
  27 other 35
  28 other 33
```

On a list the check reads, the result line says `result: readable`, and no lines are shown.

It sends exactly one command to the device, `dumpsys input` (besides the adb server's device listing that every command uses to choose the device; `--package`, below, adds one read before it), and runs the same checks on it as the crawl does right before a tap, up to the point: the window list of display 0, then the display's orientation in the `Viewport` lines. It presses nothing. The report has:

- `result`: `readable`, or the reason the crawl would record (`no_list`, `line_format`, `region_format` or `rotation`; one exception: without `--package` this command knows no app, so a valid `samsungFlags=0x1` row that the reader reaches in display 0's list gives `line_format` with rule `samsung_flags`, also where the crawl accepts it on the app's own window and may tap; in another display's list that value gives `samsung_fields`, as in the crawl), the rule that refused (see the table below) and the line it refused at, counted from 1 in its part: in the `dispatcher` part the line `Input Dispatcher State:` is line 1; in the `input_reader` part (the `Viewport` lines above it) the first line of the output is line 1; when there is not exactly one `Input Dispatcher State:` line, or the line comes after the dispatcher's part (the first line not more indented than its header ends it), the part is `output`, the whole output from its first line. Some rules have no one line to blame; then no line is named.
- `note`: one line right after the result line, only when the rule is `samsung_flags` (what it means for a crawl) or when the uid of `--package` could not be read (whatever the result). Without `--package` it reads `note: a crawl accepts samsungFlags=0x1 on the target app's own window; diagnose is not told an app (add --package PKG to test that app's windows)`. With `--package` it says instead that the window is not the given app's own window by the crawl's owner uid and title test, or, when the app's uid could not be read, that no window counted as its own and a crawl of it would refuse every tap with the tap window check on. With `--package` and a uid that could not be read, any other result has `note: the given app's uid could not be read (dumpsys package); no window counted as its own`. JSON has the same sentence (without `note: `) in `note`, and no `note` otherwise.
- `the display's list`: the window list the reader took as display 0's, if any: whether it is a `Display:` section or the one list of every display (API 24 to 28), whether the reader got to it (it reads other displays' lists first and stops at the first refusal; a list it started to read counts as reached, also when it refused at its first line), how many window lines it read into a window there, and whether the check refused in it. Other displays' lists are not described: a window name that holds line breaks could have made them.
- `lines`: the failing line (marked `>`) and up to two lines before and after it in the same part; when no one line is to blame, the reader's own headings instead (its header and the headings of the display's list), at most 40. Each line is shown as its number, kind and length. Counts and lengths stop at 9999 when the report is printed: past that the text shows `9999+` and JSON shows 9999 (the Python object keeps the exact numbers).

A line's kind is what the reader made of it, with its own anchored patterns, where it reads: `heading` (its header, and the display's `Display:`, `Windows:`, `logicalSize=` and the line its list ended at), `window_row` (a window line it read into a window, or the window line a rule about window lines refused at), `transform` and `matrix_row` (the lines after a window line it read, and the display's transform line), `viewport` (a `Viewport` line of display 0 it read for the orientation), `blank`, and `other` for every other line, whatever it holds.

So the default report is built only from a closed vocabulary: uiprobe's own fixed words (the notice, labels, reasons, rule names, part names, line kinds) and numbers uiprobe counted (line numbers, lengths, windows read). No field name, value, flag, row or display number, orientation, sign or other character of the device's output is in it; a test walks the text, the JSON and the Python object of every rule case, capture, hostile input and reviewer's input, and of mutated outputs, and finds nothing else. The counts, the kinds and which lines are shown are what the reader read, so they can differ between outputs the reader judges the same (a window name that holds line breaks can add a line the reader reads, or change a count); they say something about the device, as the lengths do (how long a window title's line is).

With `--show-device-text` the report also has, for each shown line, its indent and tokens, every list the reader found (with its place among the lists), and the rows' forms (whether names are quoted, which fields follow them). Those come from the device: field names and values (as types such as `<num>` or as words such as `true`), known flag names, unknown flag names that are upper-case words (as `<unknown_flag:NAME>`), row numbers, a `Viewport` line's orientation. Window names and app text can appear in them, with or without line breaks, and can hold a serial or personal data. In this mode the first line of the report (and `notice` in JSON) says so; read the report before you paste it anywhere. With it the failing line of the example reads:

```text
> 26 window_row 6 357: row:<num:1> name=<text:15> id=<num> displayId=<num> inputConfig=NOT_FOCUSABLE|TRUSTED_OVERLAY|SLIPPERY|<unknown_flag:SEM_FOO> alpha=<num> frame=<rect> globalScale=<num> applicationInfo.name=<blank> applicationInfo.token=<text:6> touchableRegion=<text:7> ownerPid=<num> ownerUid=<num> dispatchingTimeout=<ms> token=<hex> touchOcclusionMode=<word:15>
```

The rules, under the reason the crawl records with them (`details.rule` next to `details.unreadable` in the run folder, see [The run folder](uicrawl/run-folder.md#json-formats)):

| Reason | Rule | The check refused because |
| --- | --- | --- |
| `no_list` | `no_dispatcher` | No `Input Dispatcher State:` line. |
| `no_list` | `dispatcher_twice` | More than one `Input Dispatcher State:` line (the second is named). |
| `no_list` | `no_list` | Neither a `Windows:` list nor `Display:` sections under the header, or the display's section has no `Windows` line. |
| `no_list` | `lists_twice` | More than one `Windows` line where only one may be (the second is named). |
| `no_list` | `list_heading` | The `Windows` line says more than `Windows:`. |
| `no_list` | `list_and_sections` | Both a list directly under the header and `Display:` sections. |
| `no_list` | `display_twice` | Two `Display:` sections of the same number (`Display: 00` and `Display: 0`). |
| `no_list` | `display_missing` | No `Display:` section of display 0. |
| `no_list` | `no_rows` | The list has no window row of display 0. |
| `line_format` | `list_end` | A list does not end at a line it is known to end at (`MonitoringChannels:`, `Connections:`, `Global monitors ... display N:`, `mMaximumObscuringOpacityForTouch: ...`, `Display: N`); the line it ended at is named. |
| `line_format` | `stray_owner` | A line outside every list holds `ownerUid=`. |
| `line_format` | `orphan_line` | A line in the list comes before its first window row. |
| `line_format` | `legacy_row_in_display_list` | A list per display holds a row of API 24 to 28 (`scale=`). |
| `line_format` | `form_mismatch` | A row differs from the list's first row in form: a quoted or bare name, or which known fields it prints. |
| `line_format` | `transform_mismatch` | Some rows are followed by transform lines and others are not (when the lines after a row are not a transform line with its rows, `unknown_line` or `transform_shape` names them instead). |
| `line_format` | `unknown_line` | A line after a window row that is neither a transform line nor one of its matrix rows. |
| `line_format` | `transform_shape` | A transform line with matrix rows missing, malformed or too many (none for `IDENTITY`, three otherwise). |
| `line_format` | `row_shape` | A window line whose start is of no known form (`N: name=..., [id=N, ]displayId=N`). |
| `line_format` | `row_number` | A row number that is not the next one (rows run 0, 1, 2, ...). |
| `line_format` | `field_twice` | A field that is read appears twice in one line (`ownerUid=`, `touchableRegion=`, `inputConfig=`, `flags=`, `visible=`, `displayId=`, `portalToDisplayId=`, `samsungFlags=`, `pTouchableRegion=`, `1HXY=`). |
| `line_format` | `display_mismatch` | A row's `displayId=` differs from its `Display:` section. |
| `line_format` | `field_value` | A field that is read is named but its value does not read: a value of another form (`visible=yes`), or more text after it before the next `, key=` field. |
| `line_format` | `field_missing` | A field that is read is not there: `ownerUid=`, or both `inputConfig=` and `visible=`, or `flags=` beside `visible=`. |
| `line_format` | `unknown_flag` | A flag name in `inputConfig=` or `flags=` that uiprobe does not know, in a row of display 0 (in another display's list an `inputConfig=` name refuses only when it is not one upper-case word, while `flags=` names (API 24 to 32) refuse there too; a touch on display 0 is assumed to reach only display 0's windows, recalled Android behaviour not checked on a device). |
| `line_format` | `mixed_flags` | `inputConfig=` together with `visible=` or `flags=`. |
| `line_format` | `hex_form` | A `flags=0x...` row that is neither wholly of API 24 to 28 (`scale=`) nor of API 29 and 30 (`globalScale=`, `windowScale=` and `portalToDisplayId=`). |
| `line_format` | `portal_missing` | A row of a form that prints `portalToDisplayId=` (API 29 to 32) without it. |
| `line_format` | `samsung_fields` | A row names `samsungFlags=`, `pTouchableRegion=` or `1HXY=` (the Samsung form, API 36), but the fields after the name do not hold all three at their places with a value the phone printed (for `samsungFlags=0x1`, in another display's list). |
| `line_format` | `samsung_flags` | A window of the display's list prints `samsungFlags=0x1` and is not the app's own window (the same owner uid and title test as for the window at the point; see [Crawling from Python](uicrawl/python.md#crawling-from-python-alpha)), wherever it is in the list and whether or not it takes touches. Two Samsung phones printed that value on the app's own window only; what it means is not known. Without `--package` this command knows no app, so it names this rule for every window with that value, also where the crawl would tap; with `--package PKG` it applies the crawl's test for `PKG`. |
| `region_format` | `region_missing` | A row without `touchableRegion=`. |
| `region_format` | `region_format` | A touchable region that is not one rectangle or `<empty>`. |
| `region_format` | `region_reversed` | A touchable region whose right is left of its left, or bottom above its top. |
| `rotation` | `display_transform_missing` | The display's section prints `logicalSize=` without a display transform line, or the list has `inputConfig` rows and the section lacks either. |
| `rotation` | `display_transform` | The display's section has more than one transform line, or one that is not `transform (ROT_0) (IDENTITY)`. |
| `rotation` | `row_rotated` | A transform line of a row of display 0 rotates (not `ROT_0`). |
| `rotation` | `row_orientation` | A row of display 0 prints `displayOrientation=` other than 0. |
| `rotation` | `viewport_malformed` | A `Viewport` line of display 0 of no known form. |
| `rotation` | `scaled` | A `Viewport` line of display 0 whose logical frame differs from its physical frame. |
| `rotation` | `viewport_missing` | No `Viewport` line of display 0 above the dispatcher. |
| `rotation` | `viewport_disagree` | The `Viewport` lines of display 0 say different orientations (the first that differs is named). |
| `rotation` | `rotated` | The display is rotated (orientation 1 to 3). |
| `rotation` | `number_too_long` | A rotation, orientation or `Viewport` display number the reader reads has more digits than Python converts (4300 by default); with leading zeros it could still be 0, or display 0. |

A rule refuses only what the crawl's check refuses: running the diagnosis changes nothing in how the crawl reads the list.

Device options go after `tap-window` (`uiprobe diagnose tap-window -s SERIAL --json`) or before `diagnose`. When the arguments of `diagnose tap-window` cannot be read (an option in the wrong place, an unknown option such as `--ser SERIAL` before `diagnose`, an extra word, a malformed serial or server address), the usage error (exit 2) shows none of them, only the valid form: `uiprobe [-s SERIAL] diagnose tap-window [-s SERIAL] [--adb PATH] [--adb-server tcp:HOST:PORT] [--no-start-server] [--json] [--show-device-text] [--package PKG]` (this holds for any command line whose words include `diagnose`, unless another command is the one run, as in `uidrive -s diagnose tap ...`, where `diagnose` is the serial and `tap` reports its own errors; a serial given twice gets `--serial may be given only once`, which names neither). A serial that is well formed but matches no device is not a usage error but a device-selection error (`device_not_found`, exit 4), reported by its code alone like the other errors below. With `--json` the report is a `uiprobe.diagnose_tap_window/1` object (see [Output formats](output.md)). An error (no adb server, no such device, a failed read) is reported by its error code and exit code alone, with a fixed message: the error's own message is not printed, because it can name the device. The exit code is 0 whenever the report was printed, readable or not.

From Python, `Device.diagnose_tap_window(show_device_text=False, owned=None, named=None)` returns the report (`to_text()`, `to_dict()`, and `note`, None unless the rule is `samsung_flags` or `app_test` is `"uid_unreadable"`, which the command sets when the uid of `--package` could not be read), and `uiprobe.windowdiag.diagnose_tap_window(text, owned=None, named=None)` makes it from a saved `dumpsys input`. `named` is the title test that `samsungFlags=0x100000` and `0x100001` also need (without it they refuse with `samsung_flags`); `--package` passes the crawl's title test, and a `Device` override of `diagnose_tap_window` without a `named` parameter is called without it. For a window with `0x100000` or `0x100001` the note has its own text: `a crawl accepts samsungFlags=<value> only on the target app's own window, by its owner uid and by a title that names the app; ` followed by one of: that diagnose is not told an app, that the window's owner uid is not the given app's (by the given owned test or the crawl's owner uid test), that its title does not name the given app (by the given named test or the crawl's title test), or that the name test (`named`) was not given, so the value refuses; `<value>` is the word the row printed (`0x100000` or `0x100001`), the only text of the row it holds. The notes for `0x1` keep their texts. `owned` is a test of the app's own windows, as for `Device.window_at`; `--package` passes the crawl's test with the uid `Device.package_uid` read. With `owned` the report's `app_test` is `"tested"` (`APP_TESTED`), and its note says that the window is not the app's own window by the given owned test; the command sets `"crawl_tested"` (`APP_CRAWL_TESTED`) for the test `--package` built, and only then does the note name the crawl's owner uid and title test.

### Testing an app's own windows (`--package`)

`uiprobe diagnose tap-window --package PKG` tests the `samsungFlags=0x1` rows as a crawl of `PKG` does (`uicrawl crawl PKG --press`): such a row of display 0's list is accepted when its window is `PKG`'s own, by the crawl's own owner uid and title test (the same function, `_app_window` in `uicrawl.crawl_driver`, that the crawl calls; see [Crawling from Python](uicrawl/python.md#crawling-from-python-alpha)), and refuses with `samsung_flags` otherwise. Nothing else in the report changes: every other rule, and a `samsungFlags=0x1` row in another display's list (`samsung_fields`), refuse as before.

`PKG` is checked as `uicrawl crawl PACKAGE` checks its package (two or more segments separated by dots, each an ASCII letter followed by letters, digits or underscores; at most 255 characters); an invalid one is a usage error (exit 2) before the device is contacted, and the message does not repeat it.

With `--package` the command sends exactly these reads, in this order, and nothing that presses, types, launches or changes anything:

1. `dumpsys package PKG`: the app's uid and whether other packages share it (`Device.package_uid`, the read the crawl makes at its start; `userId=` or `appId=` and `sharedUser=` of the package's own stanza). This command reads it once; the crawl also reads it again before each tap.
2. `dumpsys input`, as without the option. The window's owner (`ownerUid=`) and title (its name) that the test compares come from this same read; no other read is made for them.

When the uid cannot be read (the package is not installed for user 0, or its stanza does not read), no window counts as the app's, so the verdict is the one without `--package`, and the report always says so in its note, whatever the result (still exit 0, no error code): with rule `samsung_flags` the note adds that a crawl of that app would refuse every tap (`cover_unknown`, `target_uid`, with the tap window check on).

The two reads are separate requests. If another device takes the same serial between them (one is unplugged and another plugged in), the uid can come from one device and the window list from the other; the report cannot tell. A crawl pins its device's transport (`Device.pin_transport`), so its requests never reach a device that later takes the serial; this command does not pin it.

`result: readable` describes the window list only, not a tap: no tap point is checked. A crawl can still refuse a tap on that device, for example with `target_uid` (the app's uid could not be read, or changed, right before the tap) or `covered_by_other` (a window of another app takes touches at the tap's point).

The report does not name `PKG`: it is your own input and is not echoed, in text or JSON, so the notice (no device serial, app or window names, coordinates, accounts or network values) stays true, and window titles are still printed only with `--show-device-text`. The report still tells something about `PKG` on the device to anyone who knows which package you gave: whether a `samsungFlags=0x1` window is its own, and, through the note, whether its uid could be read (for example, whether it is installed). The first line still names `dumpsys input` only, the read the report describes.

## Options

These options are shared by every tool (`uiprobe`, `uidrive`, `stateset`, `uicrawl`). They work before or after the command, except for `uicrawl init` and `uicrawl tree`, which accept only `--json` from this table (see [Settings file](settings.md)); `uidrive type`, which takes `-s`, `--serial`, `--adb` and `--adb-server` only before the command and refuses them after it (so that no word of the text is read as one of them; `--no-start-server` and `--json` work after it too, see [Typing text](uidrive/commands.md#typing-text)); and `diagnose`, which takes them after its check (`uiprobe diagnose tap-window --json`) or before `diagnose`.

| Option | Meaning |
| --- | --- |
| `-s SERIAL`, `--serial SERIAL` | The device to use. May be given once. Without it, the device named in `ANDROID_SERIAL` is used, else the only ready device. `uiprobe devices` lists every device, also when `-s` is given. |
| `--adb PATH` | The adb executable to run (it is run only to start the adb server): a path, or a name that is searched on `PATH` (see [Environment variables](#environment-variables)). |
| `--adb-server tcp:HOST:PORT` | The adb server to talk to. `HOST` is an IP address or `localhost` (which means `127.0.0.1`); IPv6 addresses are written in brackets, `tcp:[::1]:5037`. A scoped IPv6 address such as `tcp:[fe80::1%eth0]:5037` is accepted. Host names are not accepted, because uiprobe never makes a DNS lookup: if you use a host name with adb, write the IP address for uiprobe instead. |
| `--no-start-server` | Never start the adb server; fail if it is not running. |
| `--json` | Print JSON. Errors are printed as JSON on stdout too. |

`uicrawl crawl PACKAGE --press` also writes progress lines to stderr while it presses, for example `progress: 2m 14s of 30m, 37 of 300 actions, 12 screens, depth 3 of 5` (at most one every 5 seconds, the first one after the first action); `--quiet` turns them off, and only a pressing run takes it (given to a preview or a `--dry-run` it is a usage error, as the other pressing options). They never go to stdout, also without `--json`, where stdout holds the result. See [Pressing crawl](uicrawl/crawl.md#pressing-crawl---press).

`uiprobe --version` prints one line of plain text to stdout, such as `uiprobe 0.1.0a1.dev0` (each tool prints its own name: `uidrive --version`, `stateset --version`, `uicrawl --version`), also with `--json`, and exits without contacting the adb server. It works only before a command. All development snapshots of one version print the same line, so when you report a problem, also name the commit you installed.

## Environment variables

| Variable | Meaning |
| --- | --- |
| `ANDROID_SERIAL` | The device to use when `-s` is not given. |
| `ADB_SERVER_SOCKET` | The adb server address, `tcp:HOST:PORT`, with the same `HOST` rules as `--adb-server`. |
| `ANDROID_ADB_SERVER_ADDRESS` | The host of the adb server, as adb reads it: an IPv4 address (`192.0.2.1`), an IPv6 address in square brackets (`[::1]`, also with a zone such as `[fe80::1%eth0]`) or `localhost` (which means `127.0.0.1`). The port is `ANDROID_ADB_SERVER_PORT`, else 5037. |
| `ANDROID_ADB_SERVER_PORT` | The port of the adb server: on the host of `ANDROID_ADB_SERVER_ADDRESS` when that is set, else on `127.0.0.1`. |
| `UIPROBE_ADB` | The adb executable: a path, or a name that is searched on `PATH`. |
| `ADBWIRE_ADB` | The adb executable, in the same form, shared with the other tools built on the same adb layer; `UIPROBE_ADB` is read first. |
| `ANDROID_HOME`, `ANDROID_SDK_ROOT` | SDK directories (absolute paths; a relative one is not used); `platform-tools/adb` (`platform-tools/adb.exe` on Windows) below them is used when adb is not found otherwise; a file without permission to execute it is skipped. |

In `--adb`, `UIPROBE_ADB` and `ADBWIRE_ADB`, a name without a directory (`adb`) is searched on `PATH`, where relative and empty entries are skipped; the current directory is not searched, and a file there is written `./adb` (`./adb.exe` on Windows). A name that is not found on `PATH` and a file that cannot be executed are usage errors (exit 2). On Windows only an `.exe` file is accepted (the name `adb` means `adb.exe`): a `.bat` or `.cmd` file is a usage error, also when its path is given, because Windows runs it through `cmd.exe`, which can pick up a command from the current directory.

The adb server address is taken from `--adb-server`, then `ADB_SERVER_SOCKET`, then `ANDROID_ADB_SERVER_ADDRESS` (with `ANDROID_ADB_SERVER_PORT` or 5037 as the port), then `ANDROID_ADB_SERVER_PORT` alone (on `127.0.0.1`), then `tcp:127.0.0.1:5037`. When `ADB_SERVER_SOCKET` is set, the other two variables are not read at all. A port, from any of these, is 1 to 5 ASCII digits from 1 to 65535 (`05037` is 5037; `005037` is a usage error). The adb executable is taken from `--adb`, then `UIPROBE_ADB`, then `ADBWIRE_ADB`, then `adb` on `PATH`, then the SDK directories; a variable that names a file that does not exist is a usage error that names it, even when the next one is right. Empty variables count as unset.

`ANDROID_ADB_SERVER_ADDRESS` holds only a host. A host name (uiprobe never makes a DNS lookup), an IPv6 address without brackets (`::1`), a bracketed IPv4 address or `[localhost]`, a value with a port (`192.0.2.1:5038`), and a zone that is not letters, digits, `_` and `-` in dot-separated parts of at most 63 characters in all, are a usage error (exit 2) before anything is contacted: write the server's IP address there, or give the whole address as `ADB_SERVER_SOCKET=tcp:IP:PORT` or `--adb-server`. A zone that is well formed but names no network interface of this computer (a VPN that is down, say) is not a usage error: the server cannot be reached (`adb_server_unavailable`, exit 3), and nothing is contacted. A zone of digits only (`[fe80::1%12]`) is passed on as the interface number as written. Both hold for `--adb-server` and `ADB_SERVER_SOCKET` too. If `ANDROID_ADB_SERVER_PORT` is wrong too, its error is the one reported.

The tools start the adb server (`adb start-server`, once) only when the server is not running, you did not choose an address (by option or environment variable, `ANDROID_ADB_SERVER_ADDRESS` included), `--no-start-server` was not given, and adb can be found. adb gets an empty standard input. When it ends with an exit status other than 0, the tools try once more to connect, because another program may have started the server at the same moment. When no server comes up, the error's details hold adb's exit status and the start of what it printed, as far as there is any (see [Exit codes](output.md#exit-codes)). A non-empty `ANDROID_ADB_SERVER_ADDRESS` names the address only when neither `--adb-server` nor a non-empty `ADB_SERVER_SOCKET` is given (those win, as above); either way the address is a chosen one, so no server is started for it. When that server cannot be reached, the error's `details.start_skipped` is `disabled` with `--no-start-server` (`start_server=False` in Python), `in_launch` during `stateset launch` after its first request (also when `--no-start-server` is given too: `in_launch` wins over `disabled`), and otherwise `address_not_default`; `uiprobe diagnose` shows only the error's code, and for a refused value of the variable its own fixed usage message. An empty value counts as unset.
