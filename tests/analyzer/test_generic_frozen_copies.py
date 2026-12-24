"""Generic bodies that store a recursive class in a tuple, for docs/examples/03-advanced/20-generics.sl."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError

CLASSES = """class Node:
    pub n: int32 = 0
    pub kids: list[Node] = []
class Leaf:
    pub n: int32 = 0
"""

STORING = {
    "function": """fn hold[T](b: T) -> int32:
    let y = (b, 1)
    return 1
""",
    "called by another": """fn inner[U](b: U) -> int32:
    let y = (1, [b])
    return 1
fn hold[T](b: T) -> int32:
    return inner(b)
""",
    "lambda": """fn hold[T](b: T) -> int32:
    let f = lambda n: int32 => [(b, n)]
    f(1)
    return 1
""",
    "method": """class Box[T]:
    pub v: T
    fn new(self, v: T):
        self.v = v
    fn go(self) -> int32:
        let y = (self.v, 1)
        return 1
fn hold[T](b: T) -> int32:
    return Box(b).go()
""",
    "async": """async fn hold[T](b: T) -> int32:
    let y = (b, 1)
    return 1
""",
}


@pytest.mark.parametrize("body", STORING.values(), ids=STORING)
def test_a_generic_body_cannot_store_a_recursive_object_in_a_tuple(parse, body: str) -> None:
    with pytest.raises((SemanticError, ExceptionGroup)) as raised:
        SemanticAnalyzer(parse(f"{CLASSES}{body}let r = hold(Node())\n")).analyze()
    [error] = getattr(raised.value, "exceptions", [raised.value])
    assert (error.code, error.message) == ("E0379", "Recursive class field involving 'Node'")
    SemanticAnalyzer(parse(f"{CLASSES}{body}let r = hold(Leaf())\n")).analyze()


@pytest.mark.parametrize(
    "body",
    [
        "fn hold[T](a: T, b: T) -> T:\n    let (x, _) = (b, a)\n    return x\n",
        "fn hold[T](a: T, b: T) -> int32:\n    let kept: list[T] = [a, b]\n    return 1\n",
    ],
)
def test_a_generic_body_that_stores_no_copy_takes_a_recursive_object(parse, body: str) -> None:
    SemanticAnalyzer(parse(f"{CLASSES}{body}let r = hold(Node(), Node())\n")).analyze()
