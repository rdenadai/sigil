"""Programs that watch their own memory: the flags for the C code, and the instrumentation of the generated code."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from subprocess import CompletedProcess

# GCC leaves the conversion of a float that does not fit out of `undefined`.
UBSAN_FLAGS = (
    "-fsanitize=undefined,float-cast-overflow",
    "-fno-sanitize-recover=all",
    "-include",
    str(Path(__file__).parents[1] / "runtime" / "sanitizer_options.h"),
)
# UndefinedBehaviorSanitizer checks the C code in the same programs. It has nothing to do for the generated code.
ASAN_FLAGS = ("-fsanitize=address", *UBSAN_FLAGS, "-fno-omit-frame-pointer")

RunCommand = Callable[[list[str]], CompletedProcess[str]]


def instrument(source: Path, output: Path, run: RunCommand, *, attribute: str, passes: str) -> None:
    """Compile LLVM IR into the object `output`, with the checks of a sanitizer in each function."""
    marked, checked = (output.with_name(f"{output.stem}_{step}.ll") for step in ("marked", "checked"))
    marked.write_text(re.sub(r"^(define .*) \{$", rf"\1 {attribute} {{", source.read_text(), flags=re.MULTILINE))
    run(["opt", f"-passes={passes}", "-S", str(marked), "-o", str(checked)])
    run(["llc", "-O0", str(checked), "-filetype=obj", "-o", str(output)])


def instrument_addresses(source: Path, output: Path, run: RunCommand) -> None:
    """Compile LLVM IR into an object that AddressSanitizer checks."""
    instrument(source, output, run, attribute="sanitize_address", passes=address_passes(run))


def address_passes(run: RunCommand) -> str:
    version = re.search(r"LLVM version (\d+)", run(["opt", "--version"]).stdout)
    # LLVM 16 gave the pass another name.
    return "asan-pipeline" if version is not None and int(version[1]) <= 15 else "asan"


__all__ = ["ASAN_FLAGS", "UBSAN_FLAGS", "address_passes", "instrument", "instrument_addresses"]
