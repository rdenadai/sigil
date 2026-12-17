from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import INT32, STRING, OptionType, UnknownType
from src.lexer import Lexer
from src.parser import Parser


def test_none_initializer_refines_on_first_concrete_assignment() -> None:
    source = dedent(
        """
        fn main() -> None:
            let value = None
            value := 42
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("option_refinement.sl", source.splitlines()).tokenize()).parse()).analyze()
    value = next(scope.symbols["value"] for scope in analysis["scopes"] if "value" in scope.symbols)

    assert isinstance(value.type, OptionType)
    assert str(value.type.inner) == "int32"


def test_later_assignments_refine_only_nodes_owned_by_their_binding(parse) -> None:
    ast = parse("""let first = None
let second = None
let unresolved = None
first := 42
second := 'string'
""")
    analysis = SemanticAnalyzer(ast).analyze()

    for declaration, expected in zip(analysis["body"][:3], (INT32, STRING, UnknownType), strict=True):
        symbol_type = analysis["symbols"][declaration.value.name].type
        assert isinstance(symbol_type, OptionType)
        if expected is UnknownType:
            assert isinstance(symbol_type.inner, UnknownType)
        else:
            assert symbol_type.inner == expected
        assert analysis["node_types"][id(declaration)] == symbol_type
        assert analysis["node_types"][id(declaration.children[0])] == symbol_type
