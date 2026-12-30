"""Specialize implicit method checks for components refined by GADT arms."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("depth", [1, 2])
@pytest.mark.parametrize("noisy", [True, False])
def test_implicit_text_of_a_refined_element(tmp_path: Path, depth: int, noisy: bool) -> None:
    kind = "Noisy" if noisy else "int32"
    value = "Noisy()" if noisy else "7"
    access = "x" + ".get(0)" * depth
    for _ in range(depth):
        kind = f"list[{kind}]"
        value = f"[{value}]"
    source = f"""class Noisy:
    fn to_string(self) -> string:
        print('noise')
        return 'x'
enum E[T]:
    D {{ n: int32 }} -> E[list[T]]
    DD {{ n: int32 }} -> E[list[list[T]]]
    O
pure fn show[T](e: E[T], x: T) -> string:
    return match e:
        {"D" * depth} => `{{{access}}}`
        _ => 'other'
fn main() -> None:
    let e: E[{kind}] = E.O
    print(show(e, {value}))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if noisy:
        assert result.returncode != 0
        assert "E0393" in result.stderr
        receiver = "Noisy" if depth == 1 else kind
        assert f"'show' is declared pure but '{receiver}.to_string' is not" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "other\n"
