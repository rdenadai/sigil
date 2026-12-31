"""`--check` with `comptime`: it writes nothing, does not wait long, and treats a value that it lacks as unknown."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from src.comptime import evaluate
from src.comptime.runner import Runner
from tests.comptime.programs import errors
from tests.comptime.valid_programs import VALID_PROGRAMS

ROOT = Path(__file__).parents[2]
PROGRAM = """
fn square(x: int64) -> int64:
    return x * x

const SIZE = comptime square(2)

fn total(values: array[int64, SIZE]) -> int64:
    let sum: int64 = 0
    for value in values:
        sum += value
    return sum

fn main() -> None:
    let values: array[int64, SIZE] = ![1, 2, 3]
    print(total(values))
    print(comptime square(3))
"""


def test_a_check_without_a_build_reports_no_unknown_length(tmp_path: Path) -> None:
    runner = Runner(tmp_path, check=True)
    assert errors(tmp_path, runner, PROGRAM, check=True) == []
    # What does not depend on the length is still checked.
    found = errors(tmp_path, runner, PROGRAM.replace("print(comptime square(3))", "print(missing)"), check=True)
    assert [error.code for error in found] == ["E0361"]
    assert sorted(path.name for path in tmp_path.iterdir()) == ["main.sl"]


@pytest.mark.parametrize("source", VALID_PROGRAMS.values(), ids=VALID_PROGRAMS)
def test_a_check_without_a_build_accepts_a_valid_program(tmp_path: Path, source: str) -> None:
    assert errors(tmp_path, Runner(tmp_path, check=True), source, check=True) == []


def test_a_check_reports_what_no_value_makes_valid(tmp_path: Path) -> None:
    source = """type Port = int32 where 1 <= value <= 65535

fn text() -> string:
    return 'ab'

const A: Port = comptime text()
const B: int8 = comptime text()
const C: array[int32, comptime 2 + 2] = [1, 2]

fn main() -> None:
    print(1)
"""
    found = errors(tmp_path, Runner(tmp_path, check=True), source, check=True)
    assert [(error.line, error.message) for error in found] == [
        (6, "Cannot assign string to Port"),
        (7, "Cannot assign string to int8"),
        (8, "Cannot assign list[int32] to array[int32, ?]"),
    ]


def test_a_check_after_a_build_knows_the_length(
    tmp_path: Path, comptime_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(evaluate, "CHECK_SECONDS", 60.0)  # A busy machine would make the value unknown.
    build = tmp_path / "build"
    shutil.copytree(comptime_folder, build, ignore=shutil.ignore_patterns("*.json", ".new-*", ".sigil-runtime"))
    before = sorted(path.name for path in build.rglob("*"))
    runner = Runner(build, check=True)
    assert [error.code for error in errors(tmp_path, runner, PROGRAM, check=True)] == ["E0380"]
    failing = PROGRAM.replace("x * x", "x // (x - 3)")
    assert "E0408" in [error.code for error in errors(tmp_path, runner, failing, check=True)]
    assert sorted(path.name for path in build.rglob("*")) == before


def test_a_check_does_not_wait_for_a_long_evaluation(
    tmp_path: Path, comptime_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(evaluate, "CHECK_SECONDS", 0.5)
    endless = "fn endless() -> int64:\n    let n = 0\n    loop:\n        n := 1\n    return 1\n"
    source = f"{endless}const A = comptime endless()\nconst B = comptime endless()\n{PROGRAM.replace('[1, 2, 3]', '[1, 2, 3, 4]')}"
    started = time.monotonic()
    assert errors(tmp_path, Runner(comptime_folder, check=True), source, check=True) == []
    assert time.monotonic() - started < 5


def test_the_command_line_check(tmp_path: Path) -> None:
    program = tmp_path / "program.sl"
    program.write_text(PROGRAM.replace("total(values)", "total(4)"))
    result = subprocess.run(
        [sys.executable, "-m", "src.main", str(program), "--check", "--format=json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    json.loads(result.stdout)
    assert [path.name for path in tmp_path.iterdir()] == ["program.sl"]


@pytest.mark.parametrize(
    "place",
    [
        "const E: array[int32, D] = ![1]\n",
        "record Row:\n    cells: array[int32, D]\n",
        "fn f(x: array[int32, D]) -> None:\n    print(x)\n",
        "fn f() -> None:\n    let x: array[int32, D] = ![1]\n    print(x)\n",
    ],
)
def test_a_build_reports_an_unknown_string_as_a_length(tmp_path: Path, runner: Runner, place: str) -> None:
    source = f"""fn text() -> string:
    return 'ab'

const (D, _) = comptime (text(), 1)
{place}
fn main() -> None:
    print(1)
"""
    assert errors(tmp_path, Runner(tmp_path, check=True), source, check=True) == []
    assert [error.code for error in errors(tmp_path, runner, source)] == ["E0380"]


@pytest.mark.parametrize("literal", ["[1, 2]", "![1, 2]"])
def test_deferred_constant_still_tracks_alias_writes(tmp_path: Path, literal: str) -> None:
    source = f"""const SHARED = comptime {literal}
fn change() -> None:
    let other = SHARED
    other.set(0, 5)
fn read() -> int32:
    return comptime (SHARED.get(0) + 1)
"""
    runner = Runner(tmp_path, check=True)
    found = errors(tmp_path, runner, source, check=True)
    assert [(error.code, error.line) for error in found] == [("E0405", 6)]
    assert errors(tmp_path, runner, source.replace("other.set(0, 5)", "print(other)"), check=True) == []
    assert sorted(path.name for path in tmp_path.iterdir()) == ["main.sl"]
