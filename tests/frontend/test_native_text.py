"""Exercise Unicode traversal and runtime decoder results in the Sigil backend."""

import os
from pathlib import Path
import subprocess

import pytest

from src import main as compiler
from src.cli.toolchain import LinkOptions


@pytest.mark.e2e
def test_native_codegen_iterates_unicode_and_decodes_byte_lists(native_codegen: Path, tmp_path: Path) -> None:
    source = """import std.formats.encoding as codec
fn first(text: string) -> string:
    for scalar in `{text}!`:
        return `{scalar}`
    return ''
fn main():
    let text = 'a🙂λz'
    for index, scalar in text:
        text := 'replaced'
        if index == 0:
            continue
        if index == 3:
            break
        print(`{index}: {scalar}`)
    for _ in '':
        print('unreachable')
    print(first('é'))
    let hex = codec.from_hex('6f6b')
    print(match hex:
        Ok(bytes) => codec.from_utf8_lossy(bytes)
        Err(_) => 'unexpected error'
    )
    let base64 = codec.from_base64('8J+Zgg==')
    print(match base64:
        Ok(bytes) => codec.from_utf8_lossy(bytes)
        Err(_) => 'unexpected error'
    )
    print(match codec.from_hex('é0'):
        Ok(_) => 'unexpected success'
        Err(issue) => issue.message
    )
"""
    output = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", output],
        input=source,
        text=True,
        capture_output=True,
        timeout=20,
        env={**os.environ, "PATH": ""},
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")

    executable = tmp_path / "program"
    assert compiler.link_program(output, executable, tmp_path, LinkOptions(), sanitize=True)
    execution = subprocess.run(
        [executable],
        text=True,
        capture_output=True,
        timeout=15,
        env={**os.environ, "ASAN_OPTIONS": "detect_leaks=1:exitcode=99"},
    )
    expected = "1: 🙂\n2: λ\né\nok\n🙂\nfrom_hex: expected a digit at position 0 but got 'é'\n"
    assert (execution.returncode, execution.stdout, execution.stderr) == (0, expected, "")
