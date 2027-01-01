"""The selected method has to honor every inherited purity promise."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("noisy", [True, False])
def test_inherited_method_is_checked_even_if_another_base_made_the_promise(tmp_path: Path, noisy: bool) -> None:
    statement = "print(1)" if noisy else "let _ = 1"
    source = f"""class Promised:
    pub pure fn read(self) -> int32:
        return 1
class First:
    pub fn read(self) -> int32:
        {statement}
        return 2
class Combined(First, Promised):
    pub n: int32 = 0
fn main() -> None:
    print(Combined().read())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if noisy:
        assert result.returncode != 0
        assert "E0393" in result.stderr
        assert "'Combined' takes 'read' from 'First', which is not pure: it prints" in result.stderr
        assert "'Promised.read' is declared pure" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "2\n"


@pytest.mark.parametrize("parameter", ["U", "V"])
def test_generic_override_needs_a_promise_for_implicit_methods(tmp_path: Path, parameter: str) -> None:
    source = f"""abstract class Shape:
    pub pure fn show[U](self, item: U) -> string:
        pass
class Square(Shape):
    pub override fn show[{parameter}](self, item: {parameter}) -> string:
        return `{{item}}`
fn main() -> None:
    print(1)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0393" in result.stderr
    assert f"'Square.show' overrides a pure method but is not pure: it calls '{parameter}.to_string'" in result.stderr
    assert "Declare 'Square.show' with `pure fn`" in result.stderr
