"""Programs that watch their own memory: the flags for the C code, and the instrumentation of the generated code."""

from __future__ import annotations

import re
import subprocess
import sys
from argparse import ArgumentParser
from collections.abc import Callable
from functools import cache
from pathlib import Path
from shutil import which
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory

# GCC leaves the conversion of a float that does not fit out of `undefined`.
UBSAN_FLAGS = (
    "-fsanitize=undefined,float-cast-overflow",
    "-fno-sanitize-recover=all",
    "-include",
    str(Path(__file__).parents[1] / "runtime" / "sanitizer_options.h"),
)
# UndefinedBehaviorSanitizer checks the C code in the same programs. It has nothing to do for the generated code.
ASAN_FLAGS = ("-fsanitize=address", *UBSAN_FLAGS, "-fno-omit-frame-pointer")

_NO_SANITIZERS = """\
Error: --sanitize=address needs AddressSanitizer and UndefinedBehaviorSanitizer, and '{compiler}' cannot link them.
Debian, Ubuntu: they come with gcc
Fedora: sudo dnf install libasan libubsan
The compiler said:
{output}"""

RunCommand = Callable[[list[str]], CompletedProcess[str]]


def add_sanitize_argument(parser: ArgumentParser, only_with: str = "") -> None:
    help = f"{only_with}report invalid memory accesses and leaks, also of the C code (Linux)"
    parser.add_argument("--sanitize", choices=["address"], help=help[0].upper() + help[1:])


def missing_sanitizers(compiler: str) -> str | None:
    """Return why programs cannot be built with `ASAN_FLAGS` here, or None when they can."""
    if sys.platform != "linux":
        return "Error: --sanitize=address works only on Linux"
    if which("opt") is None:
        return "Error: --sanitize=address needs `opt` of LLVM, beside `llc`"
    if which(compiler) is None:
        return f"Command not found: {compiler}"
    # Each compiler has its own names and folders for these libraries.
    with TemporaryDirectory(prefix="sigil-sanitize-") as folder:
        source = Path(folder, "empty.c")
        source.write_text("int main(void) { return 0; }\n")
        command = [compiler, *ASAN_FLAGS, str(source), "-o", str(Path(folder, "empty"))]
        result = subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=60, check=False)
    return None if result.returncode == 0 else _NO_SANITIZERS.format(compiler=compiler, output=result.stderr.strip())


# The function that gives the constant of a literal. Without it, the one of the runtime makes an object that is counted
# and freed, so that a missing or an extra release is found. After `opt -O3` it is no longer there.
_LITERAL = re.compile(r"^define \w+ (\S+) @sigil_string_literal\(.*?^\}$", re.MULTILINE | re.DOTALL)


def instrument(source: Path, output: Path, run: RunCommand, *, attribute: str, passes: str) -> None:
    """Compile LLVM IR into the object `output`, with the checks of a sanitizer in each function."""
    marked, checked = (output.with_name(f"{output.stem}_{step}.ll") for step in ("marked", "checked"))
    llvm_ir = source.read_text()
    if attribute == "sanitize_address":
        llvm_ir = _LITERAL.sub(r"declare \1 @sigil_string_literal(\1)", llvm_ir)
    marked.write_text(re.sub(r"^(define .*) \{$", rf"\1 {attribute} {{", llvm_ir, flags=re.MULTILINE))
    run(["opt", f"-passes={passes}", "-S", str(marked), "-o", str(checked)])
    run(["llc", "-O0", str(checked), "-filetype=obj", "-o", str(output)])


def instrument_addresses(source: Path, output: Path, run: RunCommand) -> None:
    """Compile LLVM IR into an object that AddressSanitizer checks."""
    instrument(source, output, run, attribute="sanitize_address", passes=address_passes(run))


@cache
def address_passes(run: RunCommand) -> str:
    version = re.search(r"LLVM version (\d+)", run(["opt", "--version"]).stdout)
    # LLVM 16 gave the pass another name.
    return "asan-pipeline" if version is not None and int(version[1]) <= 15 else "asan"


__all__ = [
    "ASAN_FLAGS",
    "UBSAN_FLAGS",
    "add_sanitize_argument",
    "address_passes",
    "instrument",
    "instrument_addresses",
    "missing_sanitizers",
]
