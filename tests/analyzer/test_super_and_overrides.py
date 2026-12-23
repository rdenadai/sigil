"""Calls with `super` and overrides that analysis rejects."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            """class A:
    fn g[V, W](self, v: V, w: W) -> V:
        return v
class B(A):
    override fn g[W, V](self, v: V, w: W) -> V:
        return v
fn main() -> None:
    print(1)
""",
            "Override 'g' has incompatible signature",
        ),
        (
            """protocol Show:
    fn show(self) -> string
class A:
    pub fn f[V: Show](self, v: V) -> string:
        return v.show()
class B(A):
    pub override fn f[Q](self, v: Q) -> string:
        return ''
fn main() -> None:
    print(1)
""",
            "Override 'f' has incompatible signature",
        ),
    ],
)
def test_override_type_parameters_match_by_position(parse, source: str, message: str) -> None:
    # docs/examples/03-advanced/20-generics.sl
    with pytest.raises((SemanticError, ExceptionGroup)) as raised:
        SemanticAnalyzer(parse(source)).analyze()
    errors = getattr(raised.value, "exceptions", (raised.value,))
    assert any(message in str(error) for error in errors)
