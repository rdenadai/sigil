"""Programs that use std.files.fs and std.files.io files, run in a plain build and under AddressSanitizer."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from tests.e2e.native_harness import binaries, run_asan_binary

HEADER = """import std.files.fs as fs
import std.files.io as io
import std.files.path as path
from std.files.io import Buffer, File, IoError, Reader, Writer

fn show(result: Result[None, IoError]) -> None:
    match result:
        Err(error) => print(`{error.reason}: {error.message}`)
        _ => print('ok')

fn read(path: string) -> None:
    match fs.read_text(path):
        Ok(text) => print(`[{text}]`)
        Err(error) => print(`{error.reason}: {error.message}`)
        _ => print('never')

"""


def nothing(box: Path) -> None:
    pass


def run(
    tmp_path: Path,
    body: str,
    *,
    setup: Callable[[Path], None] = nothing,
    check: Callable[[Path], None] = nothing,
    returns: str = "Result[None, IoError]",
    status: int = 0,
    functions: str = "",
    input_data: str = "",
) -> tuple[str, str]:
    """Run `body` in both builds, each in a new folder of its own, which the program calls `box`."""
    box = tmp_path / "box"
    lines = "".join(f"    {line}\n" if line else "\n" for line in body.splitlines())
    end = "    return Ok(None)\n" if returns.startswith("Result") else ""
    source = f"{HEADER}{functions}fn main() -> {returns}:\n    let box = '{box}'\n{lines}{end}"
    outputs = set()
    for index, binary in enumerate(binaries(tmp_path, source)):
        shutil.rmtree(box, ignore_errors=True)
        box.mkdir()
        setup(box)
        if index == 0:
            result = subprocess.run(
                [str(binary)], cwd=box, input=input_data, capture_output=True, text=True, timeout=30
            )
        else:
            result = run_asan_binary(binary, input_data=input_data, cwd=box)
        assert result.returncode == status, result.stderr
        check(box)
        outputs.add((result.stdout.replace(str(box), "BOX"), result.stderr.replace(str(box), "BOX")))
    [output] = outputs
    return output
