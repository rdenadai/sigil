"""The files of one build: written in a folder of their own, then moved to their public names.

Two builds can share a build folder and even the name of a program, such as `x/main.sl` and `y/main.sl` with one
`--build-dir`. Under their public names one would link, run, or cache what the other wrote. The last build to
finish decides what the public files hold, and nothing in the compiler reads those back.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterable
from pathlib import Path
from tempfile import mkdtemp


def link_or_copy(source: Path, target: Path) -> None:
    """Give a file a second name, which stays when the first one is replaced."""
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


class BuildFiles:
    """A private folder beside the public files, for one build. Creating it fails with OSError."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.private = Path(mkdtemp(dir=folder, prefix=".build-"))

    def publish(self, names: Iterable[str], keep: str | None = None) -> None:
        """Move the files that the build wrote to their public names; `keep` also stays here, to be run."""
        for name in names:
            source = self.private / name
            if not source.exists():
                continue
            if name == keep:
                copy = self.private / f".{name}.public"
                link_or_copy(source, copy)
                source = copy
            source.replace(self.folder / name)

    def remove(self) -> None:
        shutil.rmtree(self.private, ignore_errors=True)
