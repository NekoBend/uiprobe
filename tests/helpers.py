"""Helpers shared by the crawl tests: the usage error of a pressing crawl."""

from __future__ import annotations


def no_out_message(file: str, *, press_in_file: bool) -> str:
    """The usage error of a pressing crawl with no --out and no runs_dir.

    `file` is the settings file as the message shows it; the text is written
    out in full so that a change of wording shows in the tests.
    """
    first = "a pressing crawl needs a folder to record the run into, and none was given"
    if press_in_file:
        first += f" (the settings file {file} says press = true)"
    lines = [
        first,
        "give one now:      add --out DIR to the same command (DIR must not exist yet)",
        f'or set it once:    runs_dir = "uiprobe-runs" in {file} (a real folder'
        " that exists, counted from the settings file's folder; each run gets a new"
        " folder inside it)",
    ]
    if press_in_file:
        lines.append(
            "or preview:        add --dry-run and remove press-only options"
            " such as --depth (a preview presses nothing)"
        )
    return "\n".join(lines)
