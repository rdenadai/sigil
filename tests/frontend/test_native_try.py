"""Check lexical cleanup during native error propagation and loop exits."""

import json
from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.native_check import run_check
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_runs_finally_on_returns_catches_and_loop_exits(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn require_value(pass_check: bool) -> Result[string, string]:
    if pass_check:
        return Ok('value')
    return Err('problem')

fn recovered(pass_check: bool) -> Result[string, string]:
    try:
        try:
            return Ok(try require_value(pass_check))
        finally:
            print('inner cleanup')
    catch Err(reason):
        return Ok(reason)
    finally:
        print('outer cleanup')

fn main():
    print(recovered(true))
    print(recovered(false))
    for number in 0..3:
        try:
            if number == 0:
                continue
            if number == 1:
                break
        finally:
            print(number)
    print('done')
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "inner cleanup\nouter cleanup\nOk(value)\ninner cleanup\nouter cleanup\nOk(problem)\n0\n1\ndone\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_runs_generator_finally_on_early_release(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn records() -> Iterator[string]:
    try:
        yield 'first'
        yield 'skipped'
    finally:
        print('released')

fn main() -> Result[None, PipelineError]:
    for item in records():
        print(item)
        break
    print('done')
    return Ok(None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(generators=True))
    assert (result.returncode, result.stdout, result.stderr) == (0, "first\nreleased\ndone\n", "")


@pytest.mark.e2e
def test_nested_catch_does_not_protect_its_own_cleanup_errors(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn work() -> Result[int32, string]:
    try:
        return Ok(1)
    finally:
        try:
            let n: int32 = try Err('other')
            print(n)
        catch _:
            let m: int32 = try Err('escape')
            print(m)
""",
        encoding="utf-8",
    )
    result = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    diagnostics = json.loads(result.stdout)["diagnostics"]
    assert [(entry["code"], entry["line"], entry["message"]) for entry in diagnostics] == [
        ("E0300", 9, "try in finally requires an exhaustive catch"),
    ]
