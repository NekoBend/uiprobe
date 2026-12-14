# uicrawl

`uicrawl` crawls the screens of an Android app. `uicrawl crawl` previews by default: it shows what a crawl would press on the screen showing now and presses nothing; with `--press` (or `press = true` in the settings file) it presses for real and records every step in a run folder. `uicrawl tree` shows a run folder as a tree, and `uicrawl init` creates the settings file `uiprobe.toml`. It is part of the uiprobe distribution, and presses through `uidrive` and `stateset`.

| Command | What it does | Details |
| --- | --- | --- |
| `crawl` | Previews what a crawl would press, using the settings file; with `--press` (or `press = true` in the file), crawls for real into a run folder. | [Crawling an app](crawl.md) |
| `tree` | Shows a crawl run folder as a tree, or as one HTML page. | [Showing a crawl run as a tree](commands.md#showing-a-crawl-run-as-a-tree) |
| `init` | Creates the settings file `uiprobe.toml`; no device needed. | [Creating the settings file](commands.md#creating-the-settings-file) |

## Safe by default

These are the defaults of a crawl. Most of them are settings you can change in `uiprobe.toml` or with an option; the fixed ones are named below. None is a guarantee (see [What uiprobe 0.1 does and does not do](../scope.md) and [Safety](../safety.md)).

- `crawl` previews and presses nothing until you give `--press` (or set `press = true` in the settings file).
- A pressing crawl runs on an emulator only. A real device needs `--allow-real-device` on every run; the settings file cannot give it.
- By default it does not press an element with a deny word (`[deny] words`; `[deny] except` and `[deny] except_phrases` let some through), a confirm button on a screen where a deny word appears anywhere (`[confirm] words`), a dialog's positive button (`refuse_dialog_confirm`), or any element of a screen that says it cannot be undone (`refuse_irreversible_screens`).
- By default it does not press switches, checkboxes and radio buttons (`skip_toggles`), sliders (`skip_sliders`), or elements with no label (`tap_unlabeled`). Text fields and password fields are never pressed, and the crawl never types; no setting changes that.
- By default it presses only in the app you name; `also_target` adds packages. A tap goes out only when the window at its point belongs to the app, checked at the last read before the tap (`--no-tap-window-check` turns it off). See [Safety](../safety.md).
- On a screen of another app it starts your app again. It presses BACK there only with `--back-on-other-screens` or `back_on_other_screens = true`; that BACK goes to the window that has the focus.
- It does not scroll unless you ask (`--scroll` or `scroll_lists = true`). The settings file `uicrawl init` writes stops a run after 300 actions or 30 minutes (`[limits]`, `--actions`, `--minutes`); a slow read can run past the time.

## Documentation

- [Commands](commands.md): `tree`, `init` and when a crawl needs a person. The options and environment variables are shared by every tool: [Options](../commands.md#options), [Environment variables](../commands.md#environment-variables).
- [Crawling an app](crawl.md): the preview and the pressing crawl, with the reasons, deny words and limits.
- [The run folder](run-folder.md): the folder and the JSON lines a run writes.
- [Settings file](../settings.md): `uiprobe.toml`.
- [Python](python.md): `uicrawl.preview` and `uicrawl.crawl_run`.
- [Safety](../safety.md) and [Output](../output.md).
