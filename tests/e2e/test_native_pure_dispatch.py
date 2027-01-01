"""Purity follows implicit method calls, overrides and protocol aliases."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(("expression", "method"), [("[...bag]", "iter"), ("1 in bag", "contains")])
@pytest.mark.parametrize("noisy", [True, False])
def test_implicit_calls_on_an_iterable(tmp_path: Path, expression: str, method: str, noisy: bool) -> None:
    effect = "print(1)" if noisy else "let _ = 1"
    source = f"""class Bag:
    pub fn iter(self) -> Iterator[int32]:
        {effect}
        return iter([1])
    pub fn contains(self, value: int32) -> bool:
        {effect}
        return value == 1
pure fn use(bag: Bag) -> Result[None, PipelineError]:
    let _ = {expression}
    return Ok(None)
fn main() -> None:
    print(1)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if noisy:
        assert result.returncode != 0
        assert "E0390" in result.stderr
        assert f"'use' is declared pure but calls 'Bag.{method}', which prints" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "1\n"


@pytest.mark.parametrize(
    ("owner", "declaration"),
    [
        ("Base", "class Base:\n    pub pure fn data(self) -> list[int32]:\n        return []"),
        ("Keeps", "protocol Keeps:\n    pure fn data(self) -> list[int32]"),
    ],
)
def test_a_pure_call_can_still_return_a_borrowed_field(tmp_path: Path, owner: str, declaration: str) -> None:
    base = "(Base)" if owner == "Base" else ""
    override = "override " if base else ""
    source = f"""{declaration}
class Item{base}:
    pub xs: list[int32] = []
    pub {override}pure fn data(self) -> list[int32]:
        return self.xs
pure fn use(item: {owner}) -> None:
    item.data().append(1)
fn main() -> None:
    use(Item())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0391" in result.stderr
    assert "changes its parameter 'item'" in result.stderr


def test_super_can_reach_a_sibling_override(tmp_path: Path) -> None:
    source = """class Root:
    pub fn read(self) -> int32:
        return 1
class Left(Root):
    pub override fn read(self) -> int32:
        return super.read()
class Right(Root):
    pub override fn read(self) -> int32:
        print(1)
        return super.read()
class Both(Left, Right):
    pub override fn read(self) -> int32:
        return super.read()
pure fn use(item: Left) -> int32:
    return item.read()
fn main() -> None:
    print(use(Both()))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0390" in result.stderr
    assert "Right.read" in result.stderr
