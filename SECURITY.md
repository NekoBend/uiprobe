# Security policy

## Reporting a vulnerability

Report a suspected vulnerability privately through GitHub: on the repository's **Security** tab, choose **Report a vulnerability**. This is the only channel for reports; there is no email address. Please do not open a public issue for a vulnerability. When you are not sure whether something is a security problem, report it privately anyway. Report a problem of [uidrive](https://github.com/NekoBend/uidrive), which sends input, or of the crawler [uicrawl](https://github.com/NekoBend/uicrawl) in the same way in its own repository. Report a problem of adbwire, the package that talks to the adb server, or of adbguest, which builds the helper that `uidrive type --via clipboard` places on a device, in the same way in its own repository ([adbwire](https://github.com/NekoBend/adbwire/blob/main/SECURITY.md), [adbguest](https://github.com/NekoBend/adbguest/blob/main/SECURITY.md)); when you cannot tell which of them it is, report it here.

Please include the uiprobe commit you ran (the version number does not identify a snapshot), your operating system and Python version, your Platform-Tools version (`adb version`) and the Android version or API level of the device.

A dump can hold any text that `uiautomator` reports, which may include personal data. Leave such data out of a report, or replace it with made-up text.

## Supported versions

uiprobe is alpha software, and no version is tagged yet. Only the latest commit on the `main` branch is supported.

## What counts as a vulnerability

Any way to make uiprobe break a safety, network or privacy rule that its documentation states is a vulnerability. For example:

- uiprobe connects to an address other than the adb server, or makes a DNS lookup ([network and privacy](docs/network.md)).
- An adb server that uiprobe starts itself gets `ADB_SERVER_SOCKET`, `ANDROID_ADB_SERVER_ADDRESS` or `ANDROID_ADB_SERVER_PORT` from the environment, or sends mDNS queries ([network and privacy](docs/network.md)). The docs record the mDNS check with Platform-Tools 37.0.1.
- `vibrate` sends `-f`, runs a vibrate command on a device below API 26, on API 26 to 28 for more than 200 ms, or on one whose `ro.build.version.sdk` could not be read (a `getprop` that did not exit with 0, output that does not end in a line feed, or a value that is not a number from 0 to 999 without leading zeros, read as the text `getprop` printed, less one line feed, for the property's text as Android prints it: command substitution drops NUL bytes), runs a form other than the one its level's row names, sends more than one request or sends it again, sends a duration outside 1 to 5000 ms (a repeated `--ms` included), or, on a pinned `Device`, sends its request through a transport that was not proven ([making the device vibrate](docs/stateset/commands.md#making-the-device-vibrate), [safety](docs/safety.md#what-is-sent)).
- The clipboard helper of `stateset`, which `uidrive type --via clipboard` uses, breaks a rule that the [safety notes of uidrive](https://github.com/NekoBend/uidrive/blob/main/docs/safety.md) state for it.

[docs/safety.md](docs/safety.md) also lists known limits. For example, `vibrate` exiting with 0 while the device did not vibrate (silent mode, Do Not Disturb, the vibration settings, an emulator, or on API 31 to 33 and early API 34 a vibrator service that ignores the shell as a background process) is documented behaviour. A limit as the docs describe it can go in an ordinary issue. If you find a security impact that the docs do not describe, report it privately.
