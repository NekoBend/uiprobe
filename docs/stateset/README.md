# stateset

`stateset` changes the state of an Android device: it starts an app (`launch`) and makes the device vibrate once (`vibrate`). It is part of the uiprobe distribution. Its clipboard helper (putting text on the device clipboard and clearing it) is used by `uidrive type --via clipboard`, in the distribution [uidrive](https://github.com/NekoBend/uidrive); stateset has no clipboard command of its own.

| Command | What it does | Details |
| --- | --- | --- |
| `launch` | Starts an app and waits until it is in front; `--restart` stops it first. | [Launching an app](commands.md#launching-an-app) |
| `vibrate` | Makes the device vibrate once, for example to find it; exit 0 does not prove that it vibrated. | [Making the device vibrate](commands.md#making-the-device-vibrate) |

```console
$ stateset -s emulator-5554 vibrate --ms 2000
sent a 2000 ms vibration (API 36): cmd vibrator_manager synced -B -d uiprobe oneshot 2000
```

**Both commands change the device**: `launch --restart` can lose what the app had not saved, and both send their request once and never resend it. See [Safety](../safety.md#what-is-sent).

- [Commands](commands.md): every command of stateset. The options and environment variables are shared by every tool: [Options](../commands.md#options), [Environment variables](../commands.md#environment-variables).
- [Python](python.md): `stateset.Device`.
- [Output](../output.md): JSON formats and exit codes.
