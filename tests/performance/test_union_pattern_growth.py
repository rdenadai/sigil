"""IR growth for union type patterns and type tests; coverage program: docs/examples/03-advanced/15f-union-patterns.sl."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from tests.performance.test_pipeline_performance import lex_source, parse_tokens


def _classes(count: int) -> str:
    return "".join(
        f"class C{i}:\n    pub x: int32\n\n    fn new(x: int32):\n        self.x = x\n\n" for i in range(count)
    )


def _body(shape: str, count: int) -> str:
    if shape == "match":
        arms = "".join(f"        c: C{i} => c.x\n" for i in range(count))
        return f"    return match v:\n{arms}"
    if shape == "is":
        tests = "".join(f"    if v is C{i}:\n        total := total + v.x\n" for i in range(count))
    else:
        tests = "".join(
            f"    if v is not C{i}:\n        total := total + 1\n    else:\n        total := total + v.x\n"
            for i in range(count)
        )
    return f"    let total: int32 = 0\n{tests}    return total\n"


def _ir_size(shape: str, count: int) -> int:
    members = ", ".join(f"C{i}" for i in range(count))
    source = (
        _classes(count)
        + f"fn f(v: Union[{members}]) -> int32:\n"
        + _body(shape, count)
        + "\nfn main() -> None:\n    print(f(C0(1)))\n"
    )
    return len(CodeGenerator(SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()).generate())


@pytest.mark.performance
@pytest.mark.parametrize("shape", ["match", "is", "is not"])
def test_union_member_tests_grow_linearly(shape: str) -> None:
    # One arm or test per member: doubling the members must not quadruple the IR.
    assert _ir_size(shape, 32) < 2.5 * _ir_size(shape, 16)
