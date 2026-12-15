"""The error class of uicrawl: its code, its exit code and where it is defined.

`NotEmulatorError` carries only its code; the exit code of the code is the
command line's (`uiprobe._clishared.EXIT_CODES`), and the class is not one of
the classes of `uiprobe.errors`.
"""

import pytest

from uicrawl.errors import NotEmulatorError
from uiprobe import errors
from uiprobe._clishared import EXIT_CODES
from uiprobe.errors import UiprobeError

TABLE = [
    (NotEmulatorError, "not_emulator", 17),
]


@pytest.mark.parametrize(("cls", "code", "exit_code"), TABLE)
def test_code_and_exit_code(cls, code, exit_code):
    assert cls.code == code
    assert EXIT_CODES[cls.code] == exit_code
    assert not hasattr(cls, "exit_code")
    assert not hasattr(cls, "to_dict")
    assert issubclass(cls, UiprobeError)
    assert issubclass(cls, Exception)


def test_uiprobe_errors_do_not_hold_the_class():
    # The class is of the tool that raises it.
    classes = {
        obj
        for obj in vars(errors).values()
        if isinstance(obj, type) and issubclass(obj, UiprobeError)
    }
    assert len(classes) > 10
    assert NotEmulatorError not in classes
