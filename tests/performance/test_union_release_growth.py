"""IR growth budgets for union cleanup; coverage program: docs/examples/03-advanced/15e-union-members.sl."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from tests.performance.test_pipeline_performance import lex_source, parse_tokens

SITES = {
    "return": lambda count, members: (
        "".join(f"    if n == {i}:\n        return {i}\n" for i in range(count)) + "    return n\n"
    ),
    "break": lambda count, members: (
        "    let total = 0\n    for i in 0..n:\n        let held: U = value\n"
        + "".join(f"        if i == {i}:\n            break\n" for i in range(count))
        + "        total := total + 1\n    return total\n"
    ),
    "continue": lambda count, members: (
        "    let total = 0\n    for i in 0..n:\n        let held: U = value\n"
        + "".join(f"        if i == {i}:\n            continue\n" for i in range(count))
        + "        total := total + 1\n    return total\n"
    ),
    "reassign": lambda count, members: (
        "    let held: U = value\n"
        + "".join(f"    held := Box{i % members}('{i}')\n" for i in range(count))
        + "    return n\n"
    ),
    "scope": lambda count, members: (
        "".join(f"    if n == {i}:\n        let held{i}: U = value\n        print(n)\n" for i in range(count))
        + "    return n\n"
    ),
}


@pytest.mark.performance
@pytest.mark.parametrize("site", SITES)
def test_union_cleanup_cost_per_site_does_not_grow_with_members(site: str) -> None:
    # Each cleanup site calls one shared helper instead of branching on every member.
    def ir_size(members: int, count: int) -> int:
        union = "Union[" + ", ".join(f"Box{i}" for i in range(members)) + "]"
        source = (
            "".join(
                f"class Box{i}:\n    value: string\n\n    fn new(value: string):\n        self.value = value\n\n"
                for i in range(members)
            )
            + f"fn pick(value: {union}, n: int32) -> int32:\n"
            + SITES[site](count, members).replace(": U", f": {union}")
            + "\nfn main() -> None:\n    print(pick(Box0('a'), 1))\n"
        )
        analysis = SemanticAnalyzer(parse_tokens(lex_source(source))).analyze()
        return len(CodeGenerator(analysis).generate())

    small = ir_size(4, 8) - ir_size(4, 1)
    large = ir_size(8, 8) - ir_size(8, 1)
    assert large < 1.25 * small
