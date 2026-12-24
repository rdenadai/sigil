"""What `<` and `sort` cost in the generated code, as in 03-advanced/16g-comparable.sl."""

import pytest

from tests.codegen.test_class_equality import generate

ITEM = """
class Item:
    pub size: int32 = 1
    pub fn compare(self, other: Self) -> int32:
        return self.size.compare(other.size)
"""
GENERIC = """
fn largest[T: Comparable](values: list[T], first: T) -> T:
    let best = max(first, first)
    for value in values:
        if value > best:
            best := value
    return best
fn main() -> None:
"""


@pytest.mark.parametrize("value", ["1", "2.5", "b'a'", "c'a'"])
def test_a_specialization_for_numbers_calls_nothing(value: str) -> None:
    text = generate(GENERIC + f"    [{value}].sort()\n    print(largest([{value}], {value}))\n")
    assert ".sigil.order" not in text
    assert "sigil_list_sort_by" not in text


def test_objects_and_tuples_share_one_function_for_each_type() -> None:
    text = generate(
        ITEM + GENERIC + "    [(Item(), 1)].sort()\n    print(largest([(Item(), 1)], (Item(), 2)).compare((Item(), 1)))\n"
    )
    defined = [line.split("(")[0].split("@")[1].strip('"') for line in text.splitlines() if "define" in line]
    kinds = [name.removeprefix(".sigil.order.") for name in defined if name.startswith(".sigil.order.")]
    assert sorted(kinds) == ["Item", "int32", "tuple[Item, int32]"]
