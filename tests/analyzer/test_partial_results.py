"""`Ok(...)` and `Err(...)` beside other arms: docs/examples/03-advanced/17-result-and-try.sl."""

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import analyze, errors

PRELUDE = """fn read(n: int64) -> Result[int64, string]:
    return n > 0 ? Ok(n) : Err('no')

fn rows(n: int64) -> Result[list[float64], string]:
    return Ok([1.5])

"""


@pytest.mark.parametrize(
    ("value", "kind"),
    [
        ("n > 1 ? read(n) : Ok(3)", "Result[int64, string]"),
        ("n > 1 ? Ok(3) : read(n)", "Result[int64, string]"),
        ("n > 1 ? Err('a') : read(n)", "Result[int64, string]"),
        ("n > 1 ? Ok(1) : Err('a')", "Result[int32, string]"),
        ("n > 1 ? Ok([]) : rows(n)", "Result[list[float64], string]"),
        ("n > 1 ? Ok([1, 2]) : rows(n)", "Result[list[float64], string]"),
        ("n > 1 ? Ok(1) : n > 2 ? Ok(2) : read(n)", "Result[int64, string]"),
        ("n > 1 ? (n > 2 ? Ok(1) : Ok(2)) : Err('a')", "Result[int32, string]"),
        ("match read(n):\n        Ok(v) => read(v)\n        Err(_) => Ok(7)", "Result[int64, string]"),
    ],
)
def test_the_other_arms_complete_it(tmp_path: Path, value: str, kind: str) -> None:
    analyze(
        tmp_path, f"{PRELUDE}fn f(n: int64) -> None:\n    let x = {value}\n    let same: {kind} = x\n    print(same)\n"
    )


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("Ok(1)", "Cannot infer the error type of 'Ok'"),
        ("n > 1 ? Err(1) : Err(2)", "Cannot infer the success type of 'Err'"),
        ("n > 1 ? read(n) : Ok('a')", "Ok payload string is not assignable to int64"),
    ],
)
def test_what_nothing_completes(tmp_path: Path, value: str, message: str) -> None:
    ((_, _, found),) = errors(tmp_path, f"{PRELUDE}fn f(n: int64) -> None:\n    let x = {value}\n    print(x)\n")
    assert found == message
