"""The text of syntax trees and analysis results.

Coverage program: docs/examples/01-basics/02-variables.sl.
"""

from pathlib import Path

from src.dump import dump
from src.lexer import Lexer
from src.module_compiler import analyze_module_graph
from src.module_graph import load_module_graph
from src.parser import Parser
from src.parser.schema import ASTNode, ASTType

PROGRAM = Path(__file__).parents[2] / "docs/examples/01-basics/02-variables.sl"


def _compact(text: str) -> str:
    return "".join(text.split()).replace(",)", ")").replace(",]", "]").replace(",}", "}")


def test_pretty_text_holds_the_same_values_as_repr() -> None:
    source = PROGRAM.read_text()
    parser = Parser(Lexer(filename=PROGRAM.name, lines=source.splitlines()).tokenize())
    parser.parse()
    graph = load_module_graph(PROGRAM, parser.ast, 1 << 20, entry_size=len(source), entry_digest="")
    analysis = analyze_module_graph(graph)[graph.root_name]
    for value in (parser.ast, dict(analysis), [(1,), (), [], {}, {"a": {3}}, None]):
        assert _compact(dump(value, pretty=True)) == _compact(repr(value))
    assert max(map(len, dump(parser.ast, pretty=True).splitlines())) < 200


def test_a_value_that_contains_itself_ends() -> None:
    node = ASTNode(ASTType.IDENTIFIER, value="x" * 90)
    node.metadata["self"] = node
    assert dump(node, pretty=True).count("...") == 1


def test_a_deep_tree_is_visited_once() -> None:
    visits = 0

    class Leaf:
        def __repr__(self) -> str:
            nonlocal visits
            visits += 1
            return "leaf" * 20

    node: object = Leaf()
    for _ in range(80):
        node = ASTNode(ASTType.IDENTIFIER, value=node, children=[Leaf()])
    assert "leaf" in dump(node, pretty=True)
    # Each node on the way asks a leaf at most a few times whether it fits on the line.
    assert visits < 81 * 6
