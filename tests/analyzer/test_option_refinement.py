from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import OptionType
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
