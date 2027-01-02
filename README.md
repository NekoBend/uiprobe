# uiprobe

[![ci](https://github.com/NekoBend/uiprobe/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/NekoBend/uiprobe/actions/workflows/ci.yml) [![license](https://img.shields.io/badge/license-MIT-blue)](LICENSE) [![python](https://img.shields.io/badge/python-3.12%2B-blue)](#requirements)

Read the screen of an Android app over adb, as a tree of elements or as a screenshot.

```console
$ uiprobe -s emulator-5554 dump
com.example.shop/.LoginActivity  (s-23512491bbaf)
e1 FrameLayout
├ e2 TextView "ようこそ"
├ e3 EditText id=email hint="メールアドレス" [tap]
└ e4 Button "ログイン" id=login [tap] [disabled]
  └ e5 ImageView id=icon desc="lock"
```

- **For people and programs:** a text tree, JSON, or Python objects.
- **Sends no input:** uiprobe reads. Tapping, starting apps and crawling are
  [tools of their own](#tools-built-on-uiprobe).
- **Small:** one dependency, [adbwire](https://github.com/NekoBend/adbwire), and
  nothing to install on the device.

**Status: alpha.** The commands, the JSON and the Python API may change in any
version. This is a development snapshot, version 0.1.0a1.dev0.

## Installation

uiprobe is installed from GitHub (git is needed):

```sh
pip install git+https://github.com/NekoBend/uiprobe.git
```

For the command alone, in an environment of its own:

```sh
uv tool install git+https://github.com/NekoBend/uiprobe.git
```

- **You have an older version?** Uninstall it first: see [Upgrading](docs/upgrading.md).
- **You use [logprobe](https://github.com/NekoBend/logprobe) too?** Not every version
  fits beside uiprobe: see
  [its notes](https://github.com/NekoBend/logprobe/blob/main/docs/compatibility.md#beside-uiprobe-in-one-environment).

## What it can do

| You want to | Command | Python | More |
| --- | --- | --- | --- |
| list the devices | `uiprobe devices` | `uiprobe.devices()` | [Listing devices](docs/commands.md#listing-devices) |
| read the screen showing now | `uiprobe dump` | `device.dump()` | [Dumping a screen](docs/commands.md#dumping-a-screen) |
| find elements by text, id or description | `uiprobe find --id login` | `screen.find(resource_id="login")` | [Finding elements](docs/commands.md#finding-elements) |
| take a screenshot | `uiprobe screenshot -o screen.png` | `device.screenshot()` returns PNG bytes | [Taking a screenshot](docs/commands.md#taking-a-screenshot) |
| see whether uiprobe can read the window list that uicrawl checks before a tap | `uiprobe diagnose tap-window` | `device.diagnose_tap_window()` | [Diagnosing](docs/commands.md#diagnosing-the-tap-window-check) |

To choose the device, put `-s SERIAL` before the command (`uiprobe -s SERIAL dump`).
`device` and `screen` are made as in the Python example below.

## Examples

Use a test device: `uiprobe devices` shows its serial. Put that in, and a text and an
id that are on its screen.

List the devices, then find a button on one of them:

```console
$ uiprobe devices
SERIAL            STATE         MODEL
emulator-5554     device        sdk_gphone64_x86_64
0123456789ABCDEF  unauthorized
$ uiprobe -s emulator-5554 find --text "ログイン"
1 element matches  (s-23512491bbaf)
e4 Button "ログイン" id=login [tap] [disabled] center=540,1860
```

The screen as JSON, or as a shorter text:

```sh
uiprobe -s emulator-5554 dump --json
uiprobe -s emulator-5554 dump --brief
```

The same button from Python, with the point to press:

```python
from uiprobe import Device

device = Device("emulator-5554")
screen = device.dump()
login = screen.find_one(resource_id="login")  # exactly one match, or an error
print(login.text, screen.tap_point(login))
```

## Tools built on uiprobe

They change the device, and each is installed from its own repository.

| Tool | What it does | Commands |
| --- | --- | --- |
| [stateset](https://github.com/NekoBend/stateset) | starts and stops apps, makes the device vibrate | `launch`, `vibrate` |
| [uidrive](https://github.com/NekoBend/uidrive) | sends taps, swipes, keys and text | `tap`, `swipe`, `key`, `type` |
| [uicrawl](https://github.com/NekoBend/uicrawl) | crawls an app: previews, or presses when you ask; shows a run as a tree | `crawl`, `init`, `tree` |

These commands were part of uiprobe once.
[It still says where they went](docs/commands.md#commands-that-moved).

## Good to know

- **Use an emulator, or a test device with test accounts.** Not a phone that holds
  your own accounts, payment methods or messages ([why](docs/safety.md#real-devices-and-test-accounts)).
- **uidrive and uicrawl send real input.** uidrive presses what you name, in any
  app, also a button called "Delete" or "Buy". uicrawl presses on its own when you
  say so, with `--press` or in its settings file: in the app you name, and in other
  apps too if its settings or options allow that. By default such a crawl restarts
  the app, which can lose unsaved work. Read their documentation first
  ([overview](docs/safety.md#the-tools-built-on-uiprobe)).
- **A dump holds the text on the screen,** which may be personal. Check it before
  you share it, also in an issue ([more](docs/safety.md#personal-data-in-dumps)).
- **A dump makes a temporary folder with one file on the device** and tries to remove
  both. `find` dumps the screen too ([when they can stay](docs/network.md)).
- **Which device?** A command that reads one device takes the one given with `-s`,
  else the one in `ANDROID_SERIAL`, else the only ready one. `uiprobe devices` lists
  them all ([what it asks them](docs/commands.md#listing-devices)).
- **uiprobe connects only to the adb server,** by default at `127.0.0.1:5037`. It may
  start that server when none is running ([the rules](docs/network.md)).
- **Automating an app you do not own may break its terms of service.** Read them
  first ([more](docs/safety.md#terms-of-service)).
- **Tested mostly on emulators,** and in a few supervised runs on Samsung Galaxy
  phones. Others may behave differently ([platforms](docs/scope.md#platforms)).

## Requirements

- Python 3.12 or newer. CI tests Linux and Windows, not macOS.
- `adb` from the Android SDK Platform-Tools.
- A device or an emulator that adb can see.

## Documentation

| Page | About |
| --- | --- |
| [commands.md](docs/commands.md) | the commands, options and environment variables |
| [python.md](docs/python.md) | the Python API, and where old names went |
| [output.md](docs/output.md) | JSON formats and exit codes |
| [safety.md](docs/safety.md) | what is sent, and what to watch for |
| [network.md](docs/network.md) | the adb server, network and privacy |
| [scope.md](docs/scope.md) | what uiprobe does and does not do, platforms |
| [upgrading.md](docs/upgrading.md) | coming from an older version |
| [development.md](docs/development.md) | checks, tests and the structure of the code |

## Questions and contributions

- Bugs and questions: [GitHub issues](https://github.com/NekoBend/uiprobe/issues)
- Security problems: privately, see [SECURITY.md](SECURITY.md)
- Pull requests are not accepted while uiprobe is in alpha.

## Development

With [uv](https://docs.astral.sh/uv/), from the repository root. No device is needed:

```sh
uv sync
uv run pytest
```

All checks: [development.md](docs/development.md).

## License

MIT. See [LICENSE](LICENSE).
