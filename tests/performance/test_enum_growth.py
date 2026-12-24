"""Analysis and codegen of enums that refer to each other; coverage program: docs/examples/03-advanced/15g-enums.sl."""

import sys
from collections.abc import Callable

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from tests.performance.test_pipeline_performance import lex_source, parse_tokens


def _enums(count: int, references: int) -> str:
    """Each enum refers to the ones after it, so the paths through them grow with their factorial or a power."""
    return "".join(
        f"enum E{i}:\n    Leaf{i}\n    Node{i} {{ "
        + ", ".join(f"f{j}: E{(i + j + 1) % count}" for j in range(references))
        + " }\n"
        for i in range(count)
    )


def _records(count: int, references: int) -> str:
    return "record E0:\n    x: int32\n" + "".join(
        f"record E{i}:\n" + "".join(f"    f{j}: list[E{i - 1}]\n" for j in range(references)) for i in range(1, count)
    )


def _calls(run: Callable[[], object]) -> int:
    calls = 0

    def count(_frame: object, event: str, _argument: object) -> None:
        nonlocal calls
        calls += event == "call"

    previous = sys.getprofile()
    sys.setprofile(count)
    try:
        run()
    finally:
        sys.setprofile(previous)
    return calls


@pytest.mark.performance
@pytest.mark.parametrize(
    ("declarations", "last"),
    [(_enums(9, 9), 0), (_enums(16, 4), 0), (_records(16, 4), 15)],
    ids=["9 enums that refer to all", "16 enums with 4 references", "16 records with 4 references"],
)
def test_types_that_refer_to_each_other(declarations: str, last: int) -> None:
    # Text, equality, hashing, and task checks each look at every type once, not once per path to it.
    source = declarations + (
        f"fn show(values: list[E{last}]) -> string:\n    return `{{values}}`\n"
        f"fn main() -> None:\n    let values: list[E{last}] = []\n    print(show(values))\n"
        f"    print(values == values)\n    let keys: map[E{last}, int32] = {{}}\n    print(keys)\n"
    ).replace(*(("E15, int32", "int32, E15") if last else ("", "")))
    tree = parse_tokens(lex_source(source))
    assert _calls(lambda: CodeGenerator(SemanticAnalyzer(tree).analyze()).generate()) < 400_000
