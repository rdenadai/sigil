"""Which types have an order, and the errors of the others."""

from pathlib import Path
from textwrap import dedent

import pytest

from tests.analyzer.purity.programs import errors
from tests.analyzer.test_core_protocols import analyze, failure

# Coverage: docs/examples/03-advanced/16g-comparable.sl

PLAIN = "class Item:\n    pub size: int32 = 1\n"
OTHER = "class Item:\n    pub fn compare(self, other: Self) -> bool:\n        return true\n"
GOOD = "class Item:\n    pub fn compare(self, other: Self) -> int32:\n        return 0\n"
NO_METHOD = ("'Item' has no method 'compare'", "Declare `fn compare(self, other: Self) -> int32` in 'Item'")
WRONG = (
    "'Item.compare' does not have the signature that the built-in operation calls",
    "Declare `fn compare(self, other: Self) -> int32`, or compare with a method of another name",
)
GENERIC = """
fn sorted[T](values: list[T]) -> list[T]:
    values.sort()
    return values
"""


def error_in_main(classes: str, statement: str):
    return failure(f"{dedent(classes)}\nfn main() -> None:\n    let item = Item()\n    {statement}\n")


@pytest.mark.parametrize(("classes", "problem"), [(PLAIN, NO_METHOD), (OTHER, WRONG)])
@pytest.mark.parametrize(
    ("statement", "code", "message"),
    [
        ("print(item < item)", "E0300", "Cannot compare Item with Item"),
        ("print(item < item <= item)", "E0300", "Cannot compare Item with Item"),
        ("print((1, item) >= (1, item))", "E0300", "Cannot compare tuple[int32, Item] with tuple[int32, Item]"),
        ("[item].sort()", "E0300", "list.sort does not support element type Item"),
        ("sorted([item])", "E0300", "list.sort does not support element type Item"),
        ("sorted([(1, item)])", "E0300", "list.sort does not support element type tuple[int32, Item]"),
        ("print(min(item, item))", "E0307", "min expects values that have an order, got Item"),
    ],
)
def test_an_object_needs_the_method(
    classes: str, problem: tuple[str, str], statement: str, code: str, message: str
) -> None:
    error = error_in_main(classes + GENERIC, statement)
    assert (error.code, error.message, error.note, error.help) == (code, message, *problem)


@pytest.mark.parametrize(
    ("body", "performs"), [("perform Log.log('a')\n        return 0", "Log"), ("input()\n        return 0", "Blocking")]
)
def test_a_method_that_performs_an_effect_gives_no_order(body: str, performs: str) -> None:
    effects = " & {Log}" if performs == "Log" else ""
    classes = f"""
effect Log:
    fn log(text: string) -> None:
        ...
class Item:
    pub fn compare(self, other: Self) -> int32{effects}:
        {body}
"""
    for statement in ("print(item < item)", "[item].sort()", "print(max(item, item))"):
        assert error_in_main(classes, statement).note == (
            f"'Item.compare' performs {performs}, and the runtime calls it where no handler can run"
        )


@pytest.mark.parametrize(
    ("statement", "code", "message"),
    [
        ("print(1 < item)", "E0300", "Cannot compare int32 with Item"),
        ("print(Child() < item)", "E0300", "Cannot compare Child with Item"),
        ("print(any(1, item) < item)", "E0300", "Cannot compare int32 with Item"),
        ("print([1] < [1])", "E0300", "Cannot compare list[int32] with list[int32]"),
        ("print([1].compare([1]))", "E0362", "Unknown collection member 'compare'"),
        ("print(item.compare(1))", "E0307", "Argument 1 expects Item, got int32"),
        ("print(top(true))", "E0304", "Type 'bool' does not conform to protocol 'Comparable'"),
        ("print(top((1, true)))", "E0304", "Type 'tuple[int32, bool]' does not conform to protocol 'Comparable'"),
        ("print(top(Plain()))", "E0304", "Protocol 'Comparable' requires method 'compare'"),
        ("let value: Comparable = 1", "E0305", "A value of type int32 cannot become a value of protocol 'Comparable'"),
        (
            "let value: Comparable = item\n    print(value < value)",
            "E0300",
            "Cannot compare Comparable with Comparable",
        ),
        ("let value: Comparable = item\n    print(top(value))", "E0304", None),
    ],
)
def test_wrong_uses(statement: str, code: str, message: str | None) -> None:
    classes = GOOD + "class Child(Item):\n    pub a: int32 = 1\nclass Plain:\n    pub a: int32 = 1\n"
    error = error_in_main(classes + "fn top[T: Comparable](value: T) -> T:\n    return max(value, value)\n", statement)
    assert error.code == code
    assert message is None or error.message == message


@pytest.mark.parametrize("expression", ["a < b", "min(a, b) == a", "(a, 1) < (b, 1)"])
def test_a_type_parameter_needs_the_bound(expression: str) -> None:
    source = "fn less[T{}](a: T, b: T) -> bool:\n    return {}\nfn main() -> None:\n    print(less(1, 2))\n"
    error = failure(source.format("", expression))
    assert (error.note, error.help) == ("'T' can be a type without an order", "Declare it as [T: Comparable]")
    analyze(source.format(": Comparable", expression))
    ranked = "protocol Ranked:\n    fn compare(self, other: Self) -> int32\n"
    analyze(ranked + source.format(": Ranked & Stringable", expression))


def test_an_override_takes_the_class_that_declares_the_method() -> None:
    child = "class Child(Item):\n    pub override fn compare(self, other: {}) -> int32:\n        return 1\n"
    main = "fn main() -> None:\n    print(Child() < Child())\n"
    analyze(GOOD + child.format("Item") + main)
    assert failure(GOOD + child.format("Self") + main).code == "E0377"


@pytest.mark.parametrize(
    "statement",
    [
        "print(a < b)",
        "print(a < b < a)",
        "print(max(a, b).size)",
        "print(a.compare(b))",
        "print((1, a) >= (1, b))",
        "print(any(a, b) < b)",
        "[a, b].sort()",
        "print(less(a, b))",
        "print(less((1, a), (1, b)))",
    ],
)
@pytest.mark.parametrize("impure", [True, False])
def test_a_pure_function_follows_the_method(tmp_path: Path, statement: str, impure: bool) -> None:
    source = f"""
let count: int32 = 0
class Item:
    pub size: int32 = 1
    pub fn compare(self, other: Self) -> int32:
        {"count := count + 1" if impure else "let count = 1"}
        return count
fn less[T: Comparable](a: T, b: T) -> bool:
    return a < b
pure fn work(a: Item, b: Item) -> None:
    {statement.replace("print(", "keep(") if "any(" not in statement else "if any(a, b) < b:" + chr(10) + "        return"}
pure fn keep[T](value: T) -> None:
    return
fn main() -> None:
    work(Item(), Item())
"""
    found = errors(tmp_path, source)
    assert bool(found) == impure, found
    assert not impure or "assigns the module variable 'count'" in str(found), found


def test_a_bound_names_the_method_that_is_missing() -> None:
    error = error_in_main(PLAIN + "fn top[T: Comparable](value: T) -> T:\n    return value\n", "top(item)")
    assert error.help == NO_METHOD[1]
