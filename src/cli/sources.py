"""Reading and rewriting the source files that `sigil fmt` and `sigil lint` take as arguments."""

from __future__ import annotations

import errno
import os
import stat
import tempfile
from pathlib import Path

from src.cli.project import source_files
from src.main import MAX_INPUT_BYTES
from src.module_graph import read_module_bytes


class SourceError(Exception):
    """A path argument that cannot be read as a source file; the message says why."""


def source_targets(paths: list[Path]) -> list[Path]:
    """Expand each folder argument into its source files; other paths stay as given."""
    found: list[Path] = []
    for path in paths:
        found.extend(source_files(path) if path.is_dir() and not path.is_symlink() else [path])
    return found


def read_source(path: Path) -> str:
    """Return the text of a `.sl` file, refusing symlinks, other files, oversized files, and invalid UTF-8."""
    if path.is_symlink():
        raise SourceError(f"refusing to follow symlink '{path}'.")
    if path.suffix.lower() != ".sl":
        raise SourceError(f"'{path}' is not a .sl file.")
    if not path.is_file():
        raise SourceError(f"File '{path}' not found." if not path.exists() else f"'{path}' is not a regular file.")
    folder = path.parent.resolve()
    try:
        return read_module_bytes(folder, folder / path.name, MAX_INPUT_BYTES).decode("utf-8")
    except OverflowError:
        raise SourceError(f"'{path}' exceeds the {MAX_INPUT_BYTES}-byte size limit.") from None
    except (OSError, UnicodeError) as error:
        raise SourceError(f"cannot read '{path}': {error}") from None


def replace_source(path: Path, text: str) -> None:
    """Write `text` to a new file next to `path`, sync it, keep the mode, and rename it over `path`.

    A failed write keeps the original. The new file belongs to the user who writes it, and a hard link to the old
    file keeps the old text.
    """
    if not os.access(path, os.W_OK):
        # The rename would succeed in a writable folder; a read-only file says not to change it.
        raise PermissionError(errno.EACCES, "Permission denied")
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(text.encode("utf-8"))
            file.flush()
            os.fsync(file.fileno())
        os.chmod(temporary, stat.S_IMODE(os.stat(path).st_mode))
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
