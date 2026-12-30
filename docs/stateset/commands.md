# stateset commands

`stateset` changes the state of the device: `launch` starts an app and `vibrate` makes the device vibrate once. The options that every command takes (`-s`, `--adb`, `--adb-server`, `--no-start-server`, `--json`) and the environment variables are described once, in [Options](../commands.md#options) and [Environment variables](../commands.md#environment-variables); the exit codes are in [Output](../output.md#exit-codes). Error and warning lines on stderr start with `stateset:`.

## Launching an app

`stateset launch PACKAGE` starts an app through its launcher activity and waits until it is the app in front. `PACKAGE` follows the Android package rule: two or more dot-separated segments, each an ASCII letter followed by ASCII letters, digits or underscores, at most 255 characters. Anything else is a usage error (exit 2) before the adb server is contacted, so a name can never carry shell syntax to the device.

```console
$ stateset launch com.example.shop
launched com.example.shop
$ stateset launch com.example.shop --restart --timeout 20
launched com.example.shop
```

The previous version of uiprobe started apps with `monkey -p PACKAGE -c android.intent.category.LAUNCHER 1`. That turned the device's auto-rotate setting on (the system setting `accelerometer_rotation` went from 0 to 1), seen on API 24 and API 36 emulators and on a Samsung API 36 phone. uiprobe now starts apps with `am start`, which does not change it: on an API 36 emulator, the system, global and secure settings read before and after `stateset launch`, `stateset launch --restart` and a short crawl showed no setting whose value changed (auto-rotate stayed off; only new keys appeared, as they also do when nothing is sent). `monkey` is never sent, and there is no fallback to it. The commands below go through the `shell:` service, each once and never resent.

First uiprobe reads the app's launcher activity (this changes nothing on the device):

```sh
cmd package resolve-activity --brief -c android.intent.category.LAUNCHER PACKAGE; echo uiprobe-exit:$?
```

Its output must be zero or more lines of the form `priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true`, then exactly one line `PACKAGE/CLASS`, with exactly `PACKAGE` before the slash and a class made of dot-separated parts of ASCII letters, digits, `_` and `$` (it may start with `.`, at most 255 characters), and then the line `uiprobe-exit:0`, last. Anything else stops the launch before anything is sent that changes the device (`launcher_unreadable`): `No activity found` for a package that is not installed or has no launcher activity, another exit status, or output that ends early (without the last line, a component cut off at the end of the output is never taken).

With `--restart` the app is then stopped with `am force-stop --user current PACKAGE; echo uiprobe-exit:$?`, so the launch starts a fresh task. The stop names the current Android user, so it no longer reaches the app in other users or profiles (for example a work profile), which `am force-stop` without `--user` stops as well; the start below also names `--user current`, its default, explicitly. Accepted limits: Android resolves `current` again for each request, so when the device switches to another user between the stop and the start, the stop reaches the app of the user that was current then and the start the app of the new current user. The check that the app is in front after the start (below) compares only the package, not its Android user, so a copy of the app in another user or profile, which the stop no longer reaches, can take the focus and pass that check. The app loses any state it has not saved. The stop must print the line `uiprobe-exit:0` with its line feed (a carriage return before the line feed is allowed) as the last non-empty line and nothing else, empty lines aside (on the measured API 24 and API 36 emulators a stop printed nothing, also for an app that is not running or not installed; that was measured before `--user current` was added); otherwise the start is not sent. A status that is not 0 to 255, or a marker line cut before its line feed, is a failure. Then the launcher activity is read again, and the start uses that second read, since the launcher can change while the app stops (as with `monkey`, which picked it after the stop). When that second read fails, the start is not sent: the exit is 15 with `launcher_unreadable` and `details.force_stopped` `true` (the app was stopped and not started). Any other error of that read (a device error such as a timeout) keeps its own code and also carries `details.force_stopped` `true`. Without `--restart` an app that is already running comes forward where it was.

Then the app is started, with `PACKAGE/CLASS` as read:

```sh
am start -W --user current -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -n PACKAGE/CLASS; echo uiprobe-exit:$?
```

The start counts as successful only when all of this holds (empty lines are ignored, and one CR at the end of each line is cut):

- No line holds a control character, and no line starts with `Error` (API 24 prints `Error type 3` and `Error: Activity class {...} does not exist.` with exit status 0, so the status alone proves nothing).
- The last line is `uiprobe-exit:0`.
- Exactly one line `Starting: Intent { act=android.intent.action.MAIN cat=[android.intent.category.LAUNCHER] cmp=PACKAGE/CLASS }` names the component that was sent (in its short `.Name` or its full spelling).
- Exactly one line `Status: ok`.
- Exactly one line `Activity: PACKAGE/CLASS` for the same package (a reply that names another package is waited on below, and fails with `other_activity` only when the app does not come to the front). The class may differ: Settings, started as `.Settings`, reports `.homepage.SettingsHomepageActivity` on a Samsung API 36 phone and an API 36 emulator.
- Any other line is one of these, each at most once: one of the two warnings seen when the app was already running (`Warning: Activity not started, intent has been delivered to currently running top-most instance.` and `Warning: Activity not started, its current task has been brought to the front`), `LaunchState: COLD`, `LaunchState: WARM`, `LaunchState: HOT` or `LaunchState: UNKNOWN (0)` (the values seen; another one fails the start with `unexpected_output`, a message that says the LaunchState value is unknown, and the line in `details.output`), `ThisTime: N`, `TotalTime: N`, `WaitTime: N` and `Complete`.

`-W` makes `am start` wait until the launch is done; its reply may stay silent for `--timeout` seconds (at least 1 second), else the launch fails with `start_timeout`, and whether the app started is unknown.

Then uiprobe reads the foreground app (as `Device.foreground` does) about every 0.5 seconds, at least once, until it equals `PACKAGE`; `--timeout SECONDS` (a plain decimal number from 0 to 600 of at most 32 characters, default 10) limits the wait. The timeout is the latest time a read may start, not a limit on the whole wait: a read that started in time still counts, so the wait can run past the timeout by the time of that read, and by how late a pause ends when the system wakes it late. This check is made even when `am start` reported success.

Each request selects the device by its serial, as for every other command. Choosing the device, which comes first, can start the adb server when none is running, unless `--no-start-server` is given. The launch that follows never starts one: it uses only the server that is there (`adb_server_unavailable` with `details.start_skipped` `in_launch` when it is gone; start it and launch again). After its first request, the launch ends at the first request that fails, and nothing more is sent. The error is that of the request, for example `device_offline` (exit 5). When a read of the app in front hid the failure, it is `adb_error` with `details.reason` `launch_interrupted`. Accepted limit: if the device behind the serial is replaced between the launcher read and the start, the start uses the component read just before; it fails, or opens that component of the same package on the new device.

Limit: the `LaunchState:` values seen and accepted are `COLD`, `WARM`, `HOT` and `UNKNOWN (0)`. With any other value the start is not taken as a success: the launch fails with `unexpected_output`, although the app may have started.

`launch` starts the app on whatever device is selected and does not check what was in front before. It exits with 15 (`launch_failed`) when it cannot be sure the app is in front; `details.reason` says why:

| `details.reason` | Meaning |
| --- | --- |
| `launcher_unreadable` | The launcher activity could not be read on this device: the package is not installed, has no launcher activity, the read did not end with exit status 0, or the output had another shape. `details.output` is the first line that is not blank, stripped of spaces and tabs, cut to 200 characters and escaped. Nothing was stopped or started, except with `details.force_stopped` `true`: with `--restart` the read after the stop failed, so the app was stopped and not started. |
| `stop_failed` | With `--restart`, `am force-stop --user current` reported an exit status other than 0 (`details.exit_status`), no exit status, or printed something (`details.output`, escaped); each is set only when known. The start was not sent. |
| `start_failed` | `am start` printed a line starting with `Error`, or reported an exit status other than 0 (`details.exit_status`). `details.output` is the `Error:` line (else the first `Error` line, else the first line that is not blank), cut to 200 characters and escaped. |
| `other_activity` | `am start` reported success, but its `Activity:` line names an activity of another app (`details.activity`, escaped; `details.output` is that line). Seen on an API 36 emulator: after a tap on the Settings search bar opened a screen of `com.google.android.settings.intelligence` and Settings was force-stopped, starting Settings brought that screen back. The system's own activities count too (owner `android`, such as the chooser `android/com.android.internal.app.ResolverActivity`). The app is waited on as after any start, and this is reported only when it is still not in front after `--timeout`. |
| `unexpected_output` | `am start` did not report the success described above; `details.output` is the line at fault, or else its first line that is not blank, cut to 200 characters and escaped. The app may still have started. |
| `start_timeout` | The reply of `am start -W --user current` did not come: it stayed silent for `details.timeout` seconds. Whether the app started is unknown. |
| `not_in_front` | The start reported success, but the app was not in front within the timeout; `details.foreground` is the last package seen, escaped and, past 1000 characters, cut and ended with `...` (`null` when unknown) and `details.timeout` the limit. The app may still have started. |

With `--json` the result is a `uiprobe.action/1` object (see [Output formats](../output.md)); `restart` is always written.

`stateset launch` stops the app only with `--restart`. A pressing crawl of [uicrawl](https://github.com/NekoBend/uicrawl) has the opposite default.

## Making the device vibrate

`stateset vibrate [--ms N]` makes the selected device vibrate once, for example to find which phone it is. `--ms` is how long, a plain decimal integer from 1 to 5000 (default 500; leading zeros are allowed, so `000001` is 1); anything else is a usage error (exit 2) before the adb server is contacted. When `--ms` is given more than once, every value is checked and the last one is used. API 26 to 28 accept at most 200 ms, so there the default is refused, and `--ms 200` or less must be given.

```console
$ stateset vibrate
sent a 500 ms vibration (API 36): cmd vibrator_manager synced -B -d uiprobe oneshot 500
$ stateset -s emulator-5554 vibrate --ms 2000
sent a 2000 ms vibration (API 36): cmd vibrator_manager synced -B -d uiprobe oneshot 2000
```

**This is a device send of its own kind.** It is not input to the screen: no app receives it and the app in front does not matter. A crawl of [uicrawl](https://github.com/NekoBend/uicrawl) sends it only when you ask.

stateset sends one shell request, once, and never resends it, not even after a lost connection. In it the device reads its own API level and runs at most one vibrate command chosen by that level. For 500 ms the request is exactly this (one line):

```sh
nl=$(echo; echo .); nl=${nl%.}; sdk=$(getprop ro.build.version.sdk 2>/dev/null; echo ".$?"); case "$sdk" in *"$nl.0") sdk=${sdk%"$nl.0"};; *) sdk=;; esac; case "$sdk" in 2[6-8]) echo uiprobe-api:$sdk; echo uiprobe-vibrate:duration_over_limit;; 29|30) echo uiprobe-api:$sdk; cmd vibrator vibrate 500 com.android.shell; echo uiprobe-exit:$?;; 3[12]) echo uiprobe-api:$sdk; cmd vibrator_manager synced -d uiprobe oneshot 500; echo uiprobe-exit:$?;; 3[3-9]|[4-9][0-9]|[1-9][0-9][0-9]) echo uiprobe-api:$sdk; cmd vibrator_manager synced -B -d uiprobe oneshot 500; echo uiprobe-exit:$?;; [0-9]|1[0-9]|2[0-5]) echo uiprobe-api:$sdk; echo uiprobe-vibrate:unsupported;; *) echo uiprobe-vibrate:unknown_api;; esac
```

| API level | What the request runs (500 ms) |
| --- | --- |
| 0 to 25 | no vibrate command; it prints `uiprobe-api:LEVEL`, then `uiprobe-vibrate:unsupported` |
| 26 to 28 | no vibrate command, because these levels accept at most 200 ms; it prints `uiprobe-api:LEVEL`, then `uiprobe-vibrate:duration_over_limit`. For 200 ms or less: `cmd vibrator vibrate MS com.android.shell` |
| 29 and 30 | `cmd vibrator vibrate 500 com.android.shell` |
| 31 and 32 | `cmd vibrator_manager synced -d uiprobe oneshot 500` |
| 33 to 999 | `cmd vibrator_manager synced -B -d uiprobe oneshot 500` |
| anything else | no vibrate command; it prints only `uiprobe-vibrate:unknown_api` |

The level is used only when `getprop` exits with 0 and its output ends in a line feed; it is then the text `getprop` printed, exactly, less that one line feed. This holds for the property's text as Android prints it: command substitution drops NUL bytes, so a value with a NUL byte is read without it. `getprop`'s error output is discarded (`2>/dev/null`): the adb `shell:` service that uiprobe uses sends a command's error output in the same stream as its output, so the message of a failing `getprop` would otherwise end up in the reply. A command substitution such as `$(getprop ...)` would drop every trailing line feed and hide the exit status, so the request adds `.` and `getprop`'s exit status after the output (`echo ".$?"`) and keeps the value only when it ends in a line feed, `.` and `0` (`$nl.0`, with `$nl` made from `echo` the same way), removing those three characters; anything else empties it. The level must then be a number from 0 to 999 written as Android writes it: no leading zero (`036` is not 36), no sign, no space, and nothing else on the line. A `getprop` that fails, even after printing a number, output without a final line feed, a value followed by a second line feed, or one with a carriage return, takes the last row. A level row's commands print `uiprobe-api:LEVEL` first and `uiprobe-exit:STATUS` after the vibrate command.

Because the level is read in the same request that vibrates, the level that chose the command is the level of the device that runs it, whichever device is behind the serial at that moment; a level read earlier is not used. From Python, on a pinned `Device`, the request is held to the rule of an input: it goes out only on the proven transport.

The forms follow the help text each service printed on emulators at API 24, 26, 28, 30, 31, 33, 35, 36 and 37: on API 24, `cmd vibrator` printed `No shell command implementation.`; API 26 to 30 had `vibrate duration [description]`; from API 31 the `vibrator` service was gone and `vibrator_manager` offered `synced [options] <effect>...` with the effect `oneshot <duration>` and the option `-d <description>`; `-B` ("Run in the background; without this option the shell cmd will block until the vibration has completed") is listed from API 33. API 25, 27, 29, 32 and 34 were not captured. The request ran on emulators at API 24, 26, 28, 30, 31, 33, 36 and 37. On API 26 and 28 the earlier request, which had no limit check and sent the default 500 ms, was refused with `java.lang.IllegalArgumentException: maximum duration is 200` (exit status 255) and nothing vibrated; that led to the 200 ms limit check described below. With the check, 500 ms was refused by uiprobe (`duration_over_limit`) and 200 ms ran on both. The request was not run at API 25, 27, 29, 32, 34 and 35. Its case statement was also checked with `dash` (as `sh`), `bash` and `bash --posix` on a computer, with a stand-in `getprop` and `cmd`; the test suite runs it with the computer's `/bin/sh` (not on Windows).

On API 31 and later `uiprobe` is the description the device records with the vibration (`-d uiprobe`). On API 26 to 30 the request passes `com.android.shell`, the shell's own package name, instead: the `vibrator` service uses that argument as the package name for its app-op check. On an API 30 emulator, `uiprobe` in its place failed that check (a `SecurityException` in the log) and the vibration was dropped, still with exit status 0; `com.android.shell` was accepted.

API 26, 27 and 28 accept at most 200 ms: their `vibrator` service throws `IllegalArgumentException: maximum duration is 200` for a longer duration, and 200 itself is accepted. So for more than 200 ms the request runs no vibrate command on these levels, and uiprobe refuses instead of shortening the vibration. The default of 500 ms is refused there; give `--ms 200` or less. This was seen on API 26 and 28 emulators; API 27 was read from the Android source and not checked on an emulator. API 29 and 30 have no such limit, and none is assumed for later levels.

On API 27 to 30, when the request runs `cmd vibrator` (on API 27 and 28 only for 200 ms or less; for more the result is `duration_over_limit` and the service is not asked), while Do Not Disturb is on, the `vibrator` service prints a line that starts with `Ignoring because device is on DND mode` and skips the vibration, with exit status 0 (from the Android source; not checked on an emulator). The reply then has that line between `uiprobe-api:LEVEL` and `uiprobe-exit:0`, so uiprobe reports `unexpected_output` (exit 14) with the line in `details.output`.

Whether the device's vibrator service accepts the request depends on the Android version (from the Android source and the emulator checks):

- API 35 and later, and API 34 from its QPR2 update: the service accepts it even when the shell is in the background. Seen on API 36 and 37 emulators, where the service recorded the vibration as finished.
- API 31 to 33, and API 34 before QPR2: the service often ignores it, because the shell counts as a background process. On an API 33 emulator it logged `Ignoring incoming vibration as process with uid= 2000 is background` for every request. Exit 0 cannot tell.
- API 26 to 30: accepted with `com.android.shell`, as above, up to 200 ms on API 26 to 28. Seen accepted on an API 30 emulator.

Emulators have no vibrator, so a real vibration was not observed at any level. Samsung (One UI) devices are unchecked.

stateset never requests force (`-f`, which the help text describes as ignoring Do Not Disturb). The device's settings and policy, such as silent mode, Do Not Disturb or the vibration intensity, decide whether it vibrates and can suppress the vibration while the command still reports success. **Exit 0 does not prove that the device vibrated**: it means the reply was exactly two complete lines, each ending in a line feed (or a carriage return and a line feed), `uiprobe-api:LEVEL` and `uiprobe-exit:0`: the device named its level and the vibrate command reported exit status 0 and printed nothing else. An emulator has no physical vibrator.

It exits with 14 (`input_failed`, `details.command` `vibrate`, `details.duration_ms`) in these cases:

| `details.reason` | Meaning |
| --- | --- |
| `unsupported_api_level` | The device is below API 26 (`details.api_level`). Message, here for API 24: `vibrate needs Android API 26 or later and this device has API 24; no vibration command ran`. The request ran, but no vibrate command. |
| `duration_over_limit` | The device is at API 26 to 28 and more than 200 ms was asked (`details.api_level`, `details.max_duration_ms` 200). Message, here for API 26 and 500 ms: `Android API 26 accepts at most 200 ms for a shell vibration and 500 ms was asked; no vibration command ran`. The request ran, but no vibrate command. |
| `api_level_unknown` | The device's value is not a number from 0 to 999 as described above. Message: `the device's API level could not be read as a number; no vibration command ran`. The request ran, but no vibrate command. |
| `exit_status` | The vibrate command reported an exit status other than 0 (`details.exit_status`): the last line of the reply is `uiprobe-exit:N`, with N from 1 to 255 written without leading zeros. Lines before it, such as the service's message and empty lines, go into `details.output`. Message: `the vibrate command failed on the device with exit status N`. A missing service ends here, with exit status 20 on the emulators measured. |
| `no_exit_status` | Nothing followed the level line, or the reply was cut before its last line feed (`uiprobe-exit:0` with nothing or a lone carriage return after it included). For example, at API 28 and 200 ms, `uiprobe-api:28` and a line feed, then `uiprobe-exit:0` with no line feed after it, gives `no_exit_status` with `details.api_level` 28: the vibrate command ran, and its exit status line was cut. Message: `the device did not report an exit status for the vibrate command`. |
| `unexpected_output` | The vibrate command printed another line, an empty line included, before `uiprobe-exit:0`; the last line is not `uiprobe-exit:N` with N from 0 to 255 written without leading zeros (an empty last line, `uiprobe-exit:256` or `uiprobe-exit:0` followed by a carriage return included); the reply is over 65536 characters (the reply is read in full and its length is checked before it is split into lines, and a reply this long is never split: there is no `details.api_level`, and `details.output` holds up to 200 characters from the reply's first 400, with blank space at both ends removed, and is absent when those 400 are blank; a reply over 64 MiB (67108864 bytes) never gets here, because adb's transport refuses it first as an adb error, exit 10, `adb_error`, `output from the device is larger than 67108864 bytes`); or the reply does not have the request's shape at all (it does not start with `uiprobe-api:` and a level written as above, or the line after a level below 26 is not `uiprobe-vibrate:unsupported`, or the line after a level from 26 to 28 is not `uiprobe-vibrate:duration_over_limit` when more than 200 ms was asked). For example, at API 28 and 500 ms, `uiprobe-api:28` and a line feed, then `uiprobe-vibrate:duration_over_limit` with no line feed after it, gives `unexpected_output` without `details.api_level`: no vibrate command could run, but the reply is not the complete refusal. Message: `the vibrate command printed a line other than the exit status marker`. |

For the last three, `details.api_level` is there only when the reply starts with the line of a level from 26 to 999 at which the request runs a vibrate command (on API 26 to 28 only for 200 ms or less), so one may have run; `details.output` is there only when the device printed text that is not blank (cut to 200 characters); and the device may have vibrated. The reply is split into lines once, at line feeds, with one carriage return removed from each line end: a line that still ends with a carriage return after that is read as it is, so it never counts as the exit status marker. A request the adb server refuses, or a connection error that adb reports (a reset, for example), is an adb error instead and exits with its own code, as for any other command: for example 10 (`adb_error`). A connection that ends in an orderly way (end of stream) after part of the reply is not an error to adb: uiprobe reads what arrived and judges it like any reply. A part that does not form a valid reply exits with 14, usually `no_exit_status`; a part that happens to form one, for example when the service's own output ends in a complete line `uiprobe-exit:0`, is read as that reply. Exit 14 therefore does not prove that the device completed the request. After either kind of break the device may have vibrated. The read timeout of the request is the duration in seconds plus 10 seconds.

With `--json` the result is `{"schema": "uiprobe.action/1", "action": "vibrate", "duration_ms": 500, "api_level": 36, "command": "cmd vibrator_manager synced -B -d uiprobe oneshot 500", "device": {"serial": "emulator-5554"}}`; `api_level` is the level the device named in the request and `command` the vibrate command it ran, without the marker.
