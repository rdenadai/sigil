"""Implicit operations used by named arguments and built-in collection methods."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_named_text_arguments_and_plain_number_formatting_are_pure(tmp_path: Path) -> None:
    source = """pure fn show(text: string, n: float64) -> string:
    if text.split_once(':') is None and text.find_last('a') is None:
        return 'empty'
    let head = text.slice(0, end=2).pad_end(width=4, fill='x')
    return `{head} {n.to_string(decimals=2)} {n.to_string()}`
fn main() -> None:
    print(show('abc', 3.25))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "abxx 3.25 3.25\n"


def test_map_value_membership_checks_equality_instead_of_key_hashing(tmp_path: Path) -> None:
    source = """class Item:
    pub n: int32 = 1
    pub fn equals(self, other: Self) -> bool:
        print('compared')
        return self.n == other.n
pure fn contains(items: map[string, Item], target: Item) -> bool:
    return items.contains(target, by=MapPart.Value)
fn main() -> None:
    print(1)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0390" in result.stderr
    assert "prints" in result.stderr
