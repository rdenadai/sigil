"""Type aliases: the same type under a second name. Coverage: docs/examples/03-advanced/15i-type-aliases.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import errors

MAIN = "\nfn main() -> None:\n    print(1)\n"


@pytest.mark.parametrize(
    "source",
    [
        # Declarations in any order, and aliases of aliases
        "type A = Union[B, string]\ntype B = Union[C, P]\ntype C = int32\nrecord P:\n    x: C",
        # A bound, in this order too
        "record E[K: Key]:\n    k: K\ntype Key = Hashable\nfn f[T: Key](x: T) -> E[T]:\n    return E { k: x }",
        # The length of an array, and the base of a refinement
        "let N = 2\ntype Row = array[int32, N]\ntype Low = Small where value < 9\ntype Small = Num where value > 0\n"
        "type Num = int32\nfn f() -> Row:\n    let low: Low = 3\n    return ![low, 1]",
        # A type parameter hides an alias.
        "type T = string\nfn f[T](x: T) -> T:\n    return x\nlet y: int32 = f(1)",
        # A name of a basic type starts without a value.
        "type Num = int32\ntype Count = Num\nlet n: Count\nfn f() -> int32:\n    let a: Num\n    return a + n",
        # The same type in both directions
        "type Names = list[string]\nfn f(x: Names) -> list[list[string]]:\n    let y: list[Names] = [x]\n    return y",
    ],
)
def test_an_alias_can_stand_for_its_type(tmp_path: Path, source: str) -> None:
    assert errors(tmp_path, source + "\n" + MAIN) == []


@pytest.mark.parametrize(
    ("source", "code", "line", "message"),
    [
        ("type A = Union[int32, list[A]]", "E0400", 1, "The type 'A' has no end: it names itself"),
        ("type A = B\ntype B = A", "E0400", 1, "The type 'A' has no end: it names itself"),
        ("type A = B where value > 0\ntype B = A", "E0400", 1, "The type 'A' has no end: it is its own base"),
        ("record Box[T]:\n    v: T\ntype B = Box", "E0372", 3, "Generic type 'Box' expects 1 argument(s), got 0"),
        ("type B = Union[Foo, int32]\nfn f(b: B) -> None:\n    print(1)", "E0361", 1, "Unknown type 'Foo'"),
        ("type B = int32\ntype B = int64", "E0360", 2, "Type 'B' already declared"),
        ("type B = int32\nrecord B:\n    x: int32", "E0360", 2, "Record 'B' already declared"),
        ("type B = int32\nfn B() -> None:\n    print(1)", "E0360", 2, "Function 'B' already declared"),
        ("fn f() -> None:\n    type B = int32", "E0400", 2, "The type 'B' has to be declared outside of functions"),
        ("type B = list[int32]\nlet x: B[int32] = []", "E0372", 2, "'B' is not a generic type"),
        ("type B = int32\nlet x = B", "E0300", 2, "'B' names a type, not a value"),
        ("type B = list[int32]\nlet x = B()", "E0364", 2, "'B' names a type, not a function"),
        # A union has the name of its alias in a message, and a list has not.
        ("type B = Union[int32, bool]\nlet x: Option[B] = 'a'", "E0300", 2, "Cannot assign string to Option[B]"),
        ("type B = list[int32]\nlet x: B = 'a'", "E0300", 2, "Cannot assign string to list[int32]"),
    ],
)
def test_what_an_alias_cannot_be(tmp_path: Path, source: str, code: str, line: int, message: str) -> None:
    assert (code, line, message) in errors(tmp_path, source + "\n" + MAIN)


def test_an_exported_alias_needs_no_name_of_its_module(tmp_path: Path) -> None:
    (tmp_path / "shapes.sl").write_text(
        "record Hidden:\n    x: int32\nexport type Shape = Union[Hidden, int32]\ntype Inner = Shape\n"
        "export fn show(shape: Inner) -> None:\n    print(shape is int32)\n"
    )
    source = "import shapes\nfrom shapes import Shape as Form\nlet form: Form = 1\nlet other: shapes.Shape = form\n"
    assert errors(tmp_path, f"{source}shapes.show(other)\n{MAIN}") == []
    assert errors(tmp_path, f"import shapes\nshapes.show('a')\n{MAIN}") == [
        ("E0307", 2, "Argument 1 expects shapes.Shape, got string")
    ]
    assert errors(tmp_path, f"from shapes import Inner\n{MAIN}") == [
        ("E0362", 1, "Unknown symbol 'Inner' in module 'shapes'")
    ]


def test_an_alias_of_a_generic_protocol_is_a_bound(tmp_path: Path) -> None:
    shows = (
        "export protocol Show[T]:\n    fn show(self) -> T\nexport type Text = Show[string]\n"
        "export fn text[T: Text](x: T) -> string:\n    return x.show()\n"
        "export class Kept[T: Text]:\n    pub item: Option[T] = None\n"
    )
    source = """import shows
from shows import Show, Text, text, Kept

type Same = Text
type Made = Show[P]

fn one[T: Same](x: T) -> string:
    return x.show()

fn two[T: Made & Hashable](x: T) -> int32:
    return x.show().n

class Box[T: Made]:
    pub item: Option[T] = None

    fn read[U: Text](self, x: U) -> string:
        return x.show()

record P:
    n: int32

class A:
    pub fn show(self) -> string:
        return 'a'

fn use(a: A) -> None:
    print(`{one(a)}{text(a)}`)
    let kept = Kept[A]()
"""
    assert errors(tmp_path, f"{source}{MAIN}", shows=shows) == []
    found = errors(tmp_path, f"{source}    let box = Box[A]()\n{MAIN}", shows=shows)
    assert [(code, line) for code, line, _ in found] == [("E0304", 29)]


def test_a_bound_behind_the_name_of_its_module(tmp_path: Path) -> None:
    shows = (
        "export protocol Plain:\n    fn show(self) -> string\n"
        "export protocol Show[T]:\n    fn show(self) -> T\nexport type Text = Show[string]\n"
    )
    uses = """import shows

export fn one[T: shows.Plain](x: T) -> string:
    return x.show()

export fn two[T: shows.Text](x: T) -> string:
    return x.show()
"""
    source = """import uses

class A:
    pub fn show(self) -> string:
        return 'a'

fn use(a: A) -> None:
    print(uses.one(a))
    print(uses.two(a))
"""
    assert errors(tmp_path, source + MAIN, shows=shows, uses=uses) == []
    # An import of one name does not bring the others.
    uses = "from shows import Plain\nexport fn one[T: Text](x: T) -> None:\n    print(1)\n"
    assert errors(tmp_path, uses + MAIN, shows=shows)[0][::2] == ("E0361", "Unknown protocol bound 'Text'")
