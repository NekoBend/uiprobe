# Security policy

## Reporting a vulnerability

Report a suspected vulnerability privately through GitHub: on the repository's **Security** tab, choose **Report a vulnerability**. This is the only channel for reports; there is no email address. Please do not open a public issue for a vulnerability. When you are not sure whether something is a security problem, report it privately anyway.

Please include the uiprobe commit you ran (the version number does not identify a snapshot), your operating system and Python version, your Platform-Tools version (`adb version`) and the Android version or API level of the device.

A dump can hold any text that `uiautomator` reports, which may include personal data. Leave such data out of a report, or replace it with made-up text.

## Supported versions

uiprobe is alpha software, and no version is tagged yet. Only the latest commit on the `main` branch is supported.

## What counts as a vulnerability

Any way to make uiprobe break a safety, network or privacy rule that its documentation states is a vulnerability. For example:

- uiprobe connects to an address other than the adb server, or makes a DNS lookup ([network and privacy](docs/network.md)).
- An adb server that uiprobe starts itself gets `ADB_SERVER_SOCKET`, `ANDROID_ADB_SERVER_ADDRESS` or `ANDROID_ADB_SERVER_PORT` from the environment, or sends mDNS queries ([network and privacy](docs/network.md)). The docs record the mDNS check with Platform-Tools 37.0.1.
- `key` sends a key from its refused list ([safety](docs/safety.md#device-wide-keys-are-refused)).
- `vibrate` sends `-f`, sends anything below API 26, sends more than one vibrate command or sends one again, or sends a duration outside 1 to 5000 ms ([making the device vibrate](docs/commands.md#making-the-device-vibrate), [safety](docs/safety.md#what-is-sent)).
- The crawl preview sends input or an app launch to the device, or creates a file or folder on this computer ([previewing a crawl](docs/crawl.md)).
- `type --via clipboard` sends a program whose SHA-256 is not the pinned one; presses the paste key after the focused window, the activity, the field (class, id, bounds, hint, content description, text, password flag), its nearest labelled neighbours or the chain of parents above it was seen to differ from what it checked, or when anything visible in the field's window changed since the first check, or when the field is not unique on the screen; starts without a readable boot id or without a dump that says `password="false"`; prints the boot id; sends its clean-up through a failed pin check, or to a device other than the pinned one; leaves its jar on the device without saying so, an interrupt included; says `clip_cleared` for a clipboard the helper did not confirm clear, or omits the clipboard and jar state from an interrupt; sends the key later than its time limit; or puts the text, or anything the device, adb or the helper printed, in an error or an output, or keeps it as an error's cause or context ([non-ASCII text](docs/commands.md#non-ascii-text-such-as-japanese), [safety](docs/safety.md#what-is-sent)). Documented, so not vulnerabilities: a change of focus or field after the last screen capture (a neighbouring label that switches right after it included) can go undetected and the command may exit 0, and the 3-second cap bounds the time from the request for that capture to the write of the key, not when the device handles it; a replacement that reuses both the serial and the transport number after a proof can still receive the jar and the helper's launch, and a password field that takes the focus in that instant can receive the text, which verification then reports as exit 14; two fields equal in every attribute the dump shows are refused, not told apart; an app can move the focus after it received the key; the text is in the `uiprobe` process's arguments on this computer (and so possibly in the shell history) unless `--text-stdin` is used; it is on the device clipboard from the helper's start until the clear, and the overwritten clipboard is not restored; the dump taken after the paste writes the screen's text, the pasted text included, to `/data/local/tmp/uiprobe-<random>.xml` for a moment, as every dump does, and removes it; and the focus can move in the instant between the last check and the key.

[docs/safety.md](docs/safety.md) also lists known limits. For example, `tap`, `swipe` and `key` send real input to whatever screen is showing, in any app, without checking the foreground app ([what the guards cannot see](docs/safety.md#what-the-guards-cannot-see)); and deny words see only the text, description, hint and resource id that `uiautomator` reports, so an icon-only button without them has no words to match ([what deny words cannot see](docs/safety.md#what-deny-words-cannot-see)). Likewise, `vibrate` exiting with 0 while the device did not vibrate (silent mode, Do Not Disturb, the vibration settings, an emulator) is documented behaviour. A limit as the docs describe it can go in an ordinary issue. If you find a security impact that the docs do not describe, report it privately.
