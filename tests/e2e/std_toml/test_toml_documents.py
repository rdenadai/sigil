"""`std.formats.toml` with whole documents: the cases of toml-test, and random values, against the reader of Python.

Coverage program: docs/examples/02-intermediate/28d-toml-documents.sl.
"""

from __future__ import annotations

import datetime
import json
import math
import random
import struct
import subprocess
import tomllib
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, binaries, run_asan_binary
from tests.e2e.std_toml.toml_cases import CASES

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# A TOML file is written and read again. A JSON file has a value for `toml.dump`.
READER = """import std.system.env as env
import std.files.fs as fs
import std.formats.json as json
import std.formats.toml as toml

fn read(path: string) -> Result[string, Error]:
    let source = try fs.read_text(path)
    let fields = path.ends_with('.json') ? try json.parse(source) : try toml.parse(source)
    let text = try toml.dump(fields)
    let again = try toml.parse(text)
    # NaN is not equal to itself.
    assert again == fields or text.contains('nan')
    assert (try toml.dump(again)) == text
    return json.dump(text)

fn main() -> Result[None, Error]:
    let folder = env.args().get(0)
    for name in try fs.list_dir(folder):
        match read(`{folder}/{name}`):
            Ok(text) => print(`{name}:ok:{text}`)
            Err(error) => print(`{name}:error:{error.message}`)
    return Ok(None)
"""


def read_all(tmp_path: Path, files: list[bytes], ending: str) -> list[tuple[str, str]]:
    """Read each document. Returns ('ok', what `toml.dump` writes) or ('error', the message)."""
    folder = tmp_path / "cases"
    folder.mkdir()
    for index, content in enumerate(files):
        (folder / f"{index:04}{ending}").write_bytes(content)
    plain, checked = binaries(tmp_path, READER)
    result = subprocess.run([str(plain), str(folder)], capture_output=True, text=True, timeout=300, check=False)
    assert result.returncode == 0, result.stderr
    under_asan = run_asan_binary(checked, str(folder))
    assert (under_asan.returncode, under_asan.stdout) == (0, result.stdout), under_asan.stderr
    answers = [line.split(":", 2) for line in result.stdout.removesuffix("\n").split("\n")]
    assert [name for name, _, _ in answers] == [f"{index:04}{ending}" for index in range(len(files))]
    return [(kind, json.loads(text) if kind == "ok" else text) for _, kind, text in answers]


def assert_same(found: object, expected: object) -> None:
    """Compare two values of `tomllib`. A date of `expected` is a text in `found`, and 1 is not 1.0 or true."""
    if isinstance(expected, datetime.date | datetime.time):
        found = tomllib.loads(f"value = {found}")["value"]
    assert type(found) is type(expected)
    if isinstance(found, dict) and isinstance(expected, dict):
        assert found.keys() == expected.keys()
        for key, value in found.items():
            assert_same(value, expected[key])
    elif isinstance(found, list) and isinstance(expected, list):
        assert len(found) == len(expected)
        for left, right in zip(found, expected, strict=True):
            assert_same(left, right)
    elif isinstance(found, float) and isinstance(expected, float):
        assert struct.pack("d", found) == struct.pack("d", expected) or (math.isnan(found) and math.isnan(expected))
    else:
        assert found == expected


def test_the_cases_of_toml_test(tmp_path: Path) -> None:
    answers = read_all(tmp_path, list(CASES.values()), ".toml")
    for (name, source), (kind, text) in zip(CASES.items(), answers, strict=True):
        assert (kind == "ok") == name.startswith("valid/"), (name, source, text)
        if kind == "ok":
            assert_same(tomllib.loads(text), tomllib.loads(source.decode()))
        elif "not valid UTF-8" not in text:
            assert text.startswith("line "), (name, text)


TEXTS = [
    "",
    "a",
    "a.b",
    "A-1_",
    "é",
    "\U0001f600",
    '"',
    "'",
    "\\",
    "\n",
    "\t",
    "\r\n",
    "\x00",
    "\x7f",
    "#",
    "=",
    "]",
    "1",
]


def random_value(source: random.Random, depth: int) -> object:
    kind = source.randrange(9 if depth else 5)
    if kind == 0:
        return source.choice([True, False])
    if kind == 1:
        return source.choice([0, -1, 2**63 - 1, -(2**63), source.randrange(-1000, 1000)])
    if kind == 2:
        return source.choice([0.0, -0.0, 1e22, 5e-324, 1.7976931348623157e308, source.random(), source.gauss(0, 1e9)])
    if kind <= 4:
        return "".join(source.choices(TEXTS, k=source.randrange(4)))
    if kind == 5:
        return [random_value(source, depth - 1) for _ in range(source.randrange(4))]
    if kind == 6:
        return [random_table(source, depth - 1) for _ in range(source.randrange(4))]
    return random_table(source, depth - 1)


def random_table(source: random.Random, depth: int) -> dict[str, object]:
    names = ["".join(source.choices(TEXTS, k=source.randrange(3))) for _ in range(source.randrange(5))]
    return {name: random_value(source, depth) for name in names}


def test_random_values_read_back(tmp_path: Path) -> None:
    source = random.Random(65)
    values = [random_table(source, 4) for _ in range(400)]
    answers = read_all(tmp_path, [json.dumps(value).encode() for value in values], ".json")
    for value, (kind, text) in zip(values, answers, strict=True):
        assert kind == "ok", (value, text)
        assert_same(tomllib.loads(text), value)


def test_damaged_documents_are_read_as_python_reads_them(tmp_path: Path) -> None:
    source = random.Random(210)
    valid = [case.decode() for name, case in CASES.items() if name.startswith("valid/")]
    texts = []
    for _ in range(1500):
        text = source.choice(valid)
        at = source.randrange(len(text) + 1)
        texts.append(text[:at] + source.choice(["", *"\"'[]{}=.,#\n 0_e-+:TZ\\"]) + text[at + source.randrange(3) :])
    answers = read_all(tmp_path, [text.encode() for text in texts], ".toml")
    for text, (kind, written) in zip(texts, answers, strict=True):
        try:
            expected = tomllib.loads(text)
        except (tomllib.TOMLDecodeError, ValueError):
            assert kind == "error", (text, written)
            continue
        if "cannot hold" in written and kind == "error":
            continue  # Python has integers of any size.
        assert kind == "ok", (text, written)
        assert_same(tomllib.loads(written), expected)
