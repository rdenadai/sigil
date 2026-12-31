"""Compare native variant refinements in multiple generic specializations."""

import json
import os
from pathlib import Path
import subprocess

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_generic_match_uses_the_variant_result(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """enum Value[T]:
    Number { value: int32 } -> Value[int32]
    Words { value: list[T] } -> Value[list[T]]
    Direct { value: T }

fn extract[T](entry: Value[T]) -> T:
    return match entry:
        Number { value } => value
        Words { value } => value
        Direct { value } => value

fn main() -> None:
    print(extract(Value.Number { value: 7 }))
    print(extract(Value.Words { value: ['text'] }))
    print(extract(Value.Direct { value: true }))
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "7\n[text]\ntrue\n", "")


def test_fixed_result_rejects_an_impossible_pattern(native_check_binary: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """enum Value[T]:
    Number { value: int32 } -> Value[int32]
    Yes -> Value[bool]

fn flag(entry: Value[bool]) -> bool:
    return match entry:
        Number => false
        Yes => true
""",
        encoding="utf-8",
    )
    checked = subprocess.run(
        [native_check_binary, "check", "--format=json", source.name],
        cwd=tmp_path,
        env=os.environ | {"PATH": ""},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert (checked.returncode, checked.stderr) == (0, "")
    (diagnostic,) = json.loads(checked.stdout)["diagnostics"]
    assert (diagnostic["code"], diagnostic["line"], diagnostic["column"]) == ("E0321", 7, 9)
    assert diagnostic["message"] == "Number builds Value[int32], so it never matches a value of Value[bool]"


def test_a_variant_type_parameter_cannot_escape_its_match_arm(native_check_binary: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """enum Value[T]:
    Words { value: list[T] } -> Value[list[T]]
    Other { value: T }

fn stored[T](entry: Value[T]) -> int32:
    let escaped = match entry:
        Words { value } => value
        _ => []
    return 1
""",
        encoding="utf-8",
    )
    checked = subprocess.run(
        [native_check_binary, "check", "--format=json", source.name],
        cwd=tmp_path,
        env=os.environ | {"PATH": ""},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert (checked.returncode, checked.stderr) == (0, "")
    (diagnostic,) = json.loads(checked.stdout)["diagnostics"]
    assert diagnostic["code"] == "E0373"
    assert diagnostic["message"] == "The type of the match would be list[T.element], and only the arm knows T.element"
    assert diagnostic["help"] == "Give it a type without this part, or use it only in the arm"
    assert (diagnostic["line"], diagnostic["column"], diagnostic["endColumn"]) == (6, 19, 24)


@pytest.mark.e2e
def test_tuple_patterns_refine_shared_type_arguments(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """enum Carrier[T]:
    Many { items: list[T] } -> Carrier[list[T]]
    Flag -> Carrier[bool]
    Other { value: T }

fn empty_or_true[T](value: T, carrier: Carrier[T]) -> bool:
    return match (value, carrier):
        ([], Many) => true
        (true, Flag) => true
        _ => false

fn main() -> None:
    let empty: list[int32] = []
    let numbers: Carrier[list[int32]] = Carrier.Many { items: [1, 2] }
    let flag: Carrier[bool] = Carrier.Flag
    print(empty_or_true(empty, numbers))
    print(empty_or_true([7], numbers))
    print(empty_or_true(true, flag))
    print(empty_or_true(false, flag))
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "true\nfalse\ntrue\nfalse\n", "")


@pytest.mark.e2e
def test_catch_patterns_forward_unmatched_errors_after_cleanup(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """enum Failure[T]:
    Missing { name: string } -> Failure[int32]
    Other { cause: T }

fn original(missing: bool) -> Result[int32, Failure[int32]]:
    if missing:
        return Err(Failure.Missing { name: 'one' })
    return Err(Failure.Other { cause: 42 })

fn recover(missing: bool) -> Result[int32, Failure[int32]]:
    try:
        return Ok(try original(missing))
    catch Missing { name }:
        print(name)
        return Ok(1)
    finally:
        print('cleanup')

fn main() -> None:
    print(recover(true))
    print(recover(false))
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (
        0,
        "one\ncleanup\nOk(1)\ncleanup\nErr(Other { cause: 42 })\n",
        "",
    )
