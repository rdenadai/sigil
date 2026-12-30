"""Effects of implicit comparisons through options and comparison chains."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("expression", ["item == None", "None != item", "item == key", "key != item"])
def test_optional_class_equality_runs_only_when_both_operands_can_be_present(tmp_path: Path, expression: str) -> None:
    source = f"""class Key:
    pub fn equals(self, other: Self) -> bool:
        print('checked')
        return true
pure fn check(item: Option[Key], key: Key) -> bool:
    return {expression}
fn main() -> None:
    print(check(None, Key()))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if "None" in expression:
        assert result.returncode == 0, result.stderr
        assert result.stdout == ("true\n" if "==" in expression else "false\n")
    else:
        assert result.returncode != 0
        assert "E0390" in result.stderr
        assert "'Key.equals', which prints" in result.stderr


@pytest.mark.parametrize("noisy", [False, True])
def test_a_chain_can_call_the_ordering_method(tmp_path: Path, noisy: bool) -> None:
    statement = "print(1)" if noisy else "let _ = 1"
    source = f"""class Key:
    pub fn compare(self, other: Self) -> int32:
        {statement}
        return 0
pure fn check(a: Key, b: Key) -> bool:
    return a < b <= a
fn main() -> None:
    print(check(Key(), Key()))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if noisy:
        assert result.returncode != 0
        assert "E0390" in result.stderr
        assert "'Key.compare', which prints" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "false\n"
