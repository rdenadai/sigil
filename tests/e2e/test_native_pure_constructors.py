"""Pure callers must account for inherited constructors and implicit defaults."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("borrowed", [True, False])
def test_named_parent_arguments_retain_their_individual_aliases(tmp_path: Path, borrowed: bool) -> None:
    arguments = "second=items, first=[]" if borrowed else "second=[], first=items"
    source = f"""class First:
    pub first: list[int32]
    pub fn new(first: list[int32]):
        self.first = first
class Second:
    pub second: list[int32]
    pub fn new(second: list[int32]):
        self.second = second
        second.append(1)
class Pair(First, Second):
    pub n: int32 = 1
pure fn size(items: list[int32]) -> int64:
    let pair = Pair({arguments})
    return pair.second.len()
fn main() -> None:
    print(size([]))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if borrowed:
        assert result.returncode != 0
        assert "E0391" in result.stderr
        assert "changes its parameter 'items'" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "1\n"


@pytest.mark.parametrize("explicit", [True, False])
def test_parent_constructor_calls_the_concrete_text_method(tmp_path: Path, explicit: bool) -> None:
    forwarding = "    fn new(item: Loud):\n        super(item)\n" if explicit else ""
    source = f"""class Loud:
    pub fn to_string(self) -> string:
        print(1)
        return 'x'
class Box[T]:
    pub text: string = ''
    fn new(item: T):
        self.text := `{{item}}`
class Child(Box[Loud]):
    pub n: int32 = 1
{forwarding}pure fn use(item: Loud) -> int32:
    return Child(item).n
fn main() -> None:
    print(use(Loud()))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0390" in result.stderr
    assert "Loud.to_string" in result.stderr
