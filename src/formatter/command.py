"""`sigil fmt`: format files in place, report or diff the files that would change, or format standard input."""

from __future__ import annotations

import difflib
import sys
from pathlib import Path

from src import diagnostics
from src.cli.sources import SourceError, read_source, replace_source, source_targets
from src.formatter.layout import FormatError, format_source
from src.frontend.process import NativeFrontendError
from src.main import MAX_INPUT_BYTES
from src.parser import ParserError

STDIN_NAME = "<stdin>"
_UNTERMINATED = "\x00"


def run_fmt(paths: list[Path], *, check: bool, diff: bool, stdin: bool, output_format: str) -> int:
    """Return 0 on success, 1 when a file has errors or, with `check` or `diff`, would change, and 2 on misuse."""
    if stdin and paths:
        return _usage("--stdin takes no paths")
    if output_format == "json" and not stdin:
        return _usage("--format=json needs --stdin")
    if stdin:
        return _format_stdin(output_format)
    status = 0
    for path in source_targets(paths or [Path(".")]):
        status = max(status, _format_file(path, check=check, diff=diff))
    return status


def _usage(message: str) -> int:
    print(f"Error: {message}.", file=sys.stderr)
    return 2


def _format_stdin(output_format: str) -> int:
    data = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    source = None
    errors: list[BaseException]
    try:
        if len(data) > MAX_INPUT_BYTES:
            raise SyntaxError(f"standard input exceeds the {MAX_INPUT_BYTES}-byte size limit")
        try:
            source = data.decode("utf-8")
        except UnicodeError as error:
            raise SyntaxError(f"standard input is not valid UTF-8: {error}") from None
        formatted = format_source(source, STDIN_NAME)
    except ExceptionGroup as group:
        errors = list(group.exceptions)
    except (SyntaxError, FormatError, NativeFrontendError) as error:
        errors = [error]
    else:
        sys.stdout.write(formatted)
        return 0
    if output_format == "json":
        # A client tells the envelope from formatted source by the exit status. The envelope has no formatter
        # stage, so a formatter failure is reported as a parser error.
        reported = [
            ParserError(str(error)) if isinstance(error, (FormatError, NativeFrontendError)) else error
            for error in errors
        ]
        diagnostics.emit(reported, file=STDIN_NAME, out=sys.stdout)
    else:
        sys.stderr.write(diagnostics.render_text(errors, file=STDIN_NAME, source=source))
    return 1


def _format_file(path: Path, *, check: bool, diff: bool) -> int:
    try:
        source = read_source(path)
    except SourceError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    try:
        formatted = format_source(source, str(path))
    except ExceptionGroup as group:
        print(f"{path}: not formatted", file=sys.stderr)
        sys.stderr.write(diagnostics.render_text(list(group.exceptions), file=str(path), source=source))
        return 1
    except (FormatError, NativeFrontendError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    if formatted == source:
        return 0
    if check:
        print(f"would reformat {path}")
        return 1
    if diff:
        sys.stdout.write(_unified_diff(path, source, formatted))
        return 1
    try:
        replace_source(path, formatted)
    except OSError as error:
        print(f"Error: cannot write '{path}': {error}", file=sys.stderr)
        return 1
    return 0


def _unified_diff(path: Path, before: str, after: str) -> str:
    """A diff of the lines as the compiler splits them; `\\r` and form feeds end lines too."""
    old = before.splitlines()
    unterminated = bool(old) and before.splitlines(keepends=True)[-1] == old[-1]
    if unterminated:
        old[-1] += _UNTERMINATED  # The formatted last line always ends, so this one shows as removed.
    lines = difflib.unified_diff(old, after.splitlines(), str(path), str(path), lineterm="")
    return "".join(
        f"{line.removesuffix(_UNTERMINATED)}\n\\ No newline at end of file\n"
        if line.endswith(_UNTERMINATED)
        else f"{line}\n"
        for line in lines
    )
