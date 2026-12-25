"""A program that reads CSV files in both forms, built once natively and once under AddressSanitizer."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from tests.e2e.native_harness import binaries, run_asan_binary

# Four lines for each file: the rows and the maps of the whole text, and then the same two row by row.
READER = """import std.formats.csv as csv
import std.system.env as env
import std.files.fs as fs
import std.formats.json as json
from std.formats.csv import CsvError
from std.formats.json import Json

fn rows_of(rows: list[list[string]]) -> Result[string, Error]:
    let found: list[Json] = []
    for row in rows:
        let fields: list[Json] = []
        for field in row:
            fields.append(field)
        found.append(fields)
    return Ok(try json.dump(found))

fn maps_of(rows: list[map[string, string]]) -> Result[string, Error]:
    let found: list[Json] = []
    for row in rows:
        let fields: map[string, Json] = {}
        for entry in iter(row):
            fields.set(entry.key, entry.value)
        found.append(fields)
    return Ok(try json.dump(found))

fn whole_rows(path: string, delimiter: string) -> Result[string, Error]:
    return rows_of(try csv.parse_rows(try fs.read_text(path), delimiter))

fn whole_maps(path: string, delimiter: string) -> Result[string, Error]:
    return maps_of(try csv.parse(try fs.read_text(path), delimiter))

fn lazy_rows(path: string, delimiter: string) -> Result[string, Error]:
    let file = try fs.open(path)
    let found: list[list[string]] = []
    for row in csv.read_rows(file.lines(), delimiter):
        found.append(row)
    return rows_of(found)

fn lazy_maps(path: string, delimiter: string) -> Result[string, Error]:
    let file = try fs.open(path)
    let found: list[map[string, string]] = []
    for row in csv.read(file.lines(), delimiter):
        found.append(row)
    return maps_of(found)

fn show(found: Result[string, Error]) -> None:
    match found:
        Ok(text) => print(text)
        Err(error) => print(place_of(error))

fn place_of(error: Error) -> string:
    if error is CsvError:
        return `!{error.line}:{error.column}:{error.message}`
    if error is PipelineError:
        return `!{error.code}:{error.message}`
    return `!{error.message}`

fn main() -> Result[None, Error]:
    let delimiter = env.args().get(0)
    let folder = env.args().get(1)
    for name in try fs.list_dir(folder):
        let path = `{folder}/{name}`
        show(whole_rows(path, delimiter))
        show(whole_maps(path, delimiter))
        show(lazy_rows(path, delimiter))
        show(lazy_maps(path, delimiter))
    return Ok(None)
"""


def build_reader(directory: Path) -> list[Path]:
    return binaries(directory, READER)


def read_all(reader: list[Path], tmp_path: Path, texts: list[str | bytes], delimiter: str = ",") -> list[list[Any]]:
    """For each text: rows, maps, rows of the lazy form, and maps of it. An error is a string that starts with `!`."""
    folder = tmp_path / "cases"
    folder.mkdir()
    for index, text in enumerate(texts):
        (folder / f"{index:05}").write_bytes(text if isinstance(text, bytes) else text.encode())
    plain, checked = reader
    arguments = (delimiter, str(folder))
    result = subprocess.run([str(plain), *arguments], capture_output=True, text=True, timeout=300, check=False)
    assert result.returncode == 0, result.stderr
    under_asan = run_asan_binary(checked, *arguments)
    assert (under_asan.returncode, under_asan.stdout) == (0, result.stdout), under_asan.stderr
    lines = result.stdout.removesuffix("\n").split("\n")
    assert len(lines) == 4 * len(texts)
    answers = [line if line.startswith("!") else json.loads(line) for line in lines]
    return [answers[start : start + 4] for start in range(0, len(answers), 4)]
