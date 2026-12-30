# Security policy

## Reporting a vulnerability

Report a suspected vulnerability privately through GitHub: on the repository's **Security** tab, choose **Report a vulnerability**. This is the only channel for reports; there is no email address. Please do not open a public issue for a vulnerability. When you are not sure whether something is a security problem, report it privately anyway. Report a problem of [stateset](https://github.com/NekoBend/stateset), which starts and stops apps and makes a device vibrate, of [uidrive](https://github.com/NekoBend/uidrive), which sends input, or of the crawler [uicrawl](https://github.com/NekoBend/uicrawl) in the same way in its own repository. Do the same for adbwire, the package that talks to the adb server ([adbwire](https://github.com/NekoBend/adbwire/blob/main/SECURITY.md)); when you cannot tell which of them it is, report it here.

Please include the uiprobe commit you ran (the version number does not identify a snapshot), your operating system and Python version, your Platform-Tools version (`adb version`) and the Android version or API level of the device.

A dump can hold any text that `uiautomator` reports, which may include personal data. Leave such data out of a report, or replace it with made-up text.

## Supported versions

uiprobe is alpha software, and no version is tagged yet. Only the latest commit on the `main` branch is supported.

## What counts as a vulnerability

Any way to make uiprobe break a safety, network or privacy rule that its documentation states is a vulnerability. For example:

- uiprobe connects to an address other than the adb server, or makes a DNS lookup ([network and privacy](docs/network.md)).
- An adb server that uiprobe starts itself gets `ADB_SERVER_SOCKET`, `ANDROID_ADB_SERVER_ADDRESS` or `ANDROID_ADB_SERVER_PORT` from the environment, or sends mDNS queries ([network and privacy](docs/network.md)). The docs record the mDNS check with Platform-Tools 37.0.1.
- uiprobe sends a request that changes the device: input, an app start or stop, a clipboard change, a vibration, or a change of a file or a folder other than the temporary folder of its own dump and the one file in it (`dump` and `find`; [what a read sends](docs/safety.md#what-is-sent)).

[docs/safety.md](docs/safety.md) also lists known limits. For example, a window title that forges the lines of a `dumpsys` output can make uiprobe name a wrong app as the one in front. A limit as the docs describe it can go in an ordinary issue. If you find a security impact that the docs do not describe, report it privately.
