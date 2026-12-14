"""Re-exports from `uicrawl.htmlfile` for now."""

# ruff: noqa: I001 (generated list of names, sorted)
from uicrawl.htmlfile import (
    HtmlFileError as HtmlFileError,
    HtmlInterruptedError as HtmlInterruptedError,
    Path as Path,
    UiprobeError as UiprobeError,
    _plain as _plain,
    _refuse_linked_parents as _refuse_linked_parents,
    annotations as annotations,
    check_html_path as check_html_path,
    check_new_path as check_new_path,
    errno as errno,
    os as os,
    save_html as save_html,
)

__all__ = [
    "HtmlFileError",
    "HtmlInterruptedError",
    "check_html_path",
    "save_html",
]
