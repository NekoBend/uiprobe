# uidrive

`uidrive` sends input to an Android device: taps, swipes, scrolls, key presses and typed text. It is part of the uiprobe distribution, and reads the screen with uiprobe to find the element you name.

| Command | What it does | Details |
| --- | --- | --- |
| `tap` | Taps or long-presses an element or a point. | [Tapping](commands.md#tapping) |
| `swipe` | Drags one finger, or scrolls in a direction. | [Swiping and scrolling](commands.md#swiping-and-scrolling) |
| `key` | Presses one key; device-wide keys are refused. | [Pressing keys](commands.md#pressing-keys) |
| `type` | Types ASCII text into the focused field; `--via clipboard` pastes other text (it overwrites the device clipboard). | [Typing text](commands.md#typing-text) |

```console
$ uidrive -s emulator-5554 tap --id email
tapped e3 EditText id=email hint="メールアドレス" [tap] at 540,660
```

**Each of these commands changes the device**: they press what you name, in whatever app is in front, also a button called "Delete" or "Buy", and each press is sent once and never resent. See [Safety](../safety.md#what-is-sent).

`uidrive key` reads the `[keys]` lists of the settings file `uiprobe.toml` when there is one (only that table and the two version numbers are checked; see [Settings file](https://github.com/NekoBend/uicrawl/blob/main/docs/settings.md)).

- [Commands](commands.md): every command of uidrive. The options and environment variables are shared by every tool: [Options](../commands.md#options), [Environment variables](../commands.md#environment-variables).
- [Python](python.md): `uidrive.Device`.
- [Output](../output.md): JSON formats and exit codes.
