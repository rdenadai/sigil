"""The outermost end of the `sigil` and `sigilc` commands. Tests and other tools call the `main` functions instead."""

from __future__ import annotations

import atexit
import os
import sys
from typing import NoReturn


def leave(status: int) -> NoReturn:
    """End the process without freeing its memory, which takes 0.3 s after the build of a large program.

    What Python does before that still happens: the functions of `atexit`, which remove temporary folders and save the
    coverage of a subprocess in the CI, and then the flush of the two outputs.
    """
    atexit._run_exitfuncs()
    try:
        for stream in (sys.stdout, sys.stderr):
            if stream is not None:
                stream.flush()
    except (OSError, ValueError):
        sys.exit(status)  # Python meets the same problem again, reports it, and chooses the status.
    os._exit(status)


def sigil() -> NoReturn:
    from src.cli.command import main

    leave(main())


def sigilc() -> NoReturn:
    from src.main import main

    leave(main())
