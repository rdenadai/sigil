"""What `clone` costs in the generated code, as in docs/examples/03-advanced/16i-clone-and-derive.sl."""

import pytest

from tests.codegen.test_class_equality import generate

HEAD = """
@derive(Cloneable)
class Item:
    pub size: int32 = 1
record Point:
    x: int32
fn main() -> None:
"""


@pytest.mark.parametrize("value", ["1", "'a'", "Point { x: 1 }", "(1, 'a')"])
def test_a_value_that_cannot_change_is_its_own_clone(value: str) -> None:
    assert ".sigil.clone" not in generate(f"{HEAD}    let a = {value}\n    let b = clone(a)\n")


def test_a_list_of_numbers_needs_no_function_for_its_elements() -> None:
    text = generate(HEAD + "    let b = clone([1, 2])\n")
    assert 'define internal void @".sigil.clone.int32"' not in text
    assert "sigil_list_clone" in text


def test_a_type_has_one_function() -> None:
    text = generate(HEAD + "    let b = clone([Item()])\n    let c = [Item()].clone()\n    let d = clone(Item())\n")
    defined = [line for line in text.splitlines() if line.startswith("define") and ".sigil.clone." in line]
    assert len(defined) == 2


def test_a_program_that_copies_nothing_has_no_trace() -> None:
    assert ".sigil.clone" not in generate(HEAD.replace("@derive(Cloneable)\n", "") + "    print([Item()].len())\n")
