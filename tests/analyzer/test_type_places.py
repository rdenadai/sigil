"""An error of a type points at the type, and not at the declaration around it.

Coverage program: docs/examples/02-intermediate/08-collections.sl.
"""

import pytest

from src.analyzer.schema import SemanticError
from tests.analyzer.test_unknown_types import analyze


@pytest.mark.parametrize(
    ("source", "place"),
    [
        ("fn f(x: Nope) -> None:\n    print(1)", (1, 9)),
        ("fn f() -> Nope:\n    return 1", (1, 11)),
        ("async fn f(a: int32, x: Nope) -> None:\n    print(1)", (1, 25)),
        ("record R:\n    x: Nope", (2, 8)),
        ("enum E:\n    A { x: Nope }\n    B", (2, 12)),
        ("class C:\n    pub x: Nope", (2, 12)),
        ("class C:\n    fn new(x: Nope):\n        print(1)", (2, 15)),
        ("class C:\n    fn m(self) -> Nope:\n        return 1", (2, 19)),
        ("protocol P:\n    x: Nope", (2, 8)),
        ("protocol P:\n    fn m(self, x: Nope) -> None:\n        ...", (2, 19)),
        ("protocol P:\n    fn m(self) -> Nope:\n        ...", (2, 19)),
        ("effect E:\n    fn w(x: Nope) -> None:\n        ...", (2, 13)),
        ("let x: Nope = 1", (1, 8)),
        ("fn f() -> None:\n    let g = lambda x: Nope -> int32 => 1\n    print(1)", (2, 23)),
        ("fn f() -> None:\n    let g = lambda x: int32 -> Nope => 1\n    print(1)", (2, 32)),
    ],
)
def test_an_unknown_type(source: str, place: tuple[int, int]) -> None:
    with pytest.raises((ExceptionGroup, SemanticError)) as error:
        analyze(source)
    [found] = getattr(error.value, "exceptions", [error.value])
    assert (found.message, (found.line, found.column)) == ("Unknown type 'Nope'", place)
