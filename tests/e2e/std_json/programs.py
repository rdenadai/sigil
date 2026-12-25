"""A program that reads JSON texts from files, built once natively and once under AddressSanitizer."""

from __future__ import annotations

import subprocess
from pathlib import Path

from tests.e2e.native_harness import binaries, run_asan_binary

# Each document is read, written, and read again. The second text has to be the first one.
READER = """import std.system.env as env
import std.files.fs as fs
import std.formats.json as json

fn read(path: string) -> Result[string, Error]:
    let value = try json.parse_value(try fs.read_text(path))
    let text = try json.dump(value)
    let again = try json.parse_value(text)
    assert again == value
    assert (try json.dump(again)) == text
    assert (try json.dump(try json.parse_value(try json.dump(value, indent=2)))) == text
    return Ok(text)

fn main() -> Result[None, Error]:
    let folder = env.args().get(0)
    for name in try fs.list_dir(folder):
        match read(`{folder}/{name}`):
            Ok(text) => print(`{name}:ok:{text}`)
            Err(error) => print(`{name}:error:{error.message}`)
    return Ok(None)
"""


def read_all(tmp_path: Path, cases: dict[str, bytes]) -> dict[str, tuple[str, str]]:
    """Read each text with `parse_value`. Returns ('ok', what `dump` writes) or ('error', the message)."""
    folder = tmp_path / "cases"
    folder.mkdir()
    for name, content in cases.items():
        (folder / name).write_bytes(content)
    plain, checked = binaries(tmp_path, READER)
    result = subprocess.run([str(plain), str(folder)], capture_output=True, text=True, timeout=300, check=False)
    assert result.returncode == 0, result.stderr
    under_asan = run_asan_binary(checked, str(folder))
    assert (under_asan.returncode, under_asan.stdout) == (0, result.stdout), under_asan.stderr
    answers = [line.split(":", 2) for line in result.stdout.removesuffix("\n").split("\n")]
    assert [name for name, _, _ in answers] == sorted(cases)
    return {name: (kind, text) for name, kind, text in answers}
