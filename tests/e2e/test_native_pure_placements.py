"""Use the declared callable type and follow operations selected after narrowing."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_a_plain_callback_list_accepts_mixed_purity(tmp_path: Path) -> None:
    source = """pure fn square(x: int32) -> int32:
    return x * x
fn noisy(x: int32) -> int32:
    print(x)
    return x
fn main() -> None:
    let table: list[Callable[int32, int32]] = [square, noisy]
    print(table.len())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n"


def test_a_callback_parameter_needs_its_own_purity_promise(tmp_path: Path) -> None:
    source = """fn inc(x: int32) -> int32:
    return x + 1
class Box:
    pub table: list[Callable[int32, int32] & {}] = [inc]
fn fill(box: Box, given: Callable[int32, int32]) -> None:
    box.table := [inc, given]
fn main() -> None:
    print(1)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0393" in result.stderr
    assert "'given' is not pure: its type does not end with `& {}`" in result.stderr


def test_an_explicit_generic_reference_checks_pure_methods(tmp_path: Path) -> None:
    source = """protocol Show:
    fn show(self) -> int32
class Loud:
    pub fn show(self) -> int32:
        print(1)
        return 1
pure fn display[T: Show](item: T) -> int32:
    return item.show()
fn main() -> None:
    let f: Callable[Loud, int32] & {} = display[Loud]
    print(f(Loud()))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0393" in result.stderr
    assert "'display' is declared pure but 'Loud.show' is not" in result.stderr


def test_type_test_narrows_the_receiver_of_an_implicit_text_call(tmp_path: Path) -> None:
    source = """class Loud:
    pub fn to_string(self) -> string:
        print(1)
        return 'x'
pure fn describe(x: Union[int32, Loud]) -> string:
    return x is Loud ? `{x}` : ''
fn main() -> None:
    print(describe(0))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0390" in result.stderr
    assert "calls 'Loud.to_string', which prints" in result.stderr
