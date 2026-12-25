"""Methods of `string`, `char` and floats that change a text: docs/examples/01-basics/05d-text-operations.sl."""

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import errors


def test_types_and_purity(tmp_path: Path) -> None:
    source = """pure fn all_of(text: string, c: char, small: float32, large: float64, n: int32) -> list[string]:
    let parts: Option[tuple[string, string]] = text.split_once(':')
    let last: Option[int64] = text.find_last('a')
    let known: bool = c.is_letter() or c.is_digit() or c.is_space() or parts is None or last is None
    let result: list[string] = text.lines()
    result.append(text.lower().upper().trim_start().trim_end().slice(n).slice(0, end=3).repeat(n))
    result.append(text.pad_start(n).pad_end(width=n, fill='.').pad_end(n, c))
    result.append(`{c.lower()}{c.upper()}{small.to_string(decimals=n)}{large.to_string(2)}{large.to_string()}{known}`)
    return result
"""
    assert errors(tmp_path, source) == []


@pytest.mark.parametrize(
    ("expression", "code", "message"),
    [
        ("'a'.slice()", "E0306", "Missing required argument 'start'"),
        ("'a'.slice(0, 1, 2)", "E0306", "Function expects at most 2 arguments"),
        ("'a'.slice('b')", "E0307", "Argument 1 expects int64, got string"),
        ("'a'.pad_end(3, '..')", "E0307", "Argument 2 expects char, got string"),
        ("'a'.pad_end(3, '')", "E0307", "Argument 2 expects char, got string"),
        ("'a'.pad_end(3, by='.')", "E0363", "Unknown argument 'by'"),
        ("'a'.lower(1)", "E0306", "string.lower expects no arguments"),
        ("c'a'.slice(1)", "E0362", "Unknown char member 'slice'"),
        ("(1.5).to_string(digits=2)", "E0363", "Unknown argument 'digits'"),
        ("(1.5).lower()", "E0362", "Unknown float32 member 'lower'"),
        ("(1).to_string(decimals=2)", "E0306", "to_string expects no arguments"),
    ],
)
def test_wrong_calls(tmp_path: Path, expression: str, code: str, message: str) -> None:
    found = errors(tmp_path, f"fn main() -> None:\n    print({expression})\n")
    assert [(error[0], error[2]) for error in found] == [(code, message)]
