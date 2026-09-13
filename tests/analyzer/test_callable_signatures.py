from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import FunctionType
from src.lexer import Lexer
from src.parser import Parser


def test_parameterized_callable_checks_signature() -> None:
    source = dedent(
        """
        fn add(left: int32, right: int32) -> int32:
            return left + right

        fn main() -> None:
            let operation: Callable[int32, int32, int32] = add
            let value: int32 = operation(1, 2)
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("callable_types.sl", source.splitlines()).tokenize()).parse()).analyze()
    operation = next(scope.symbols["operation"] for scope in analysis["scopes"] if "operation" in scope.symbols)

    assert isinstance(operation.type, FunctionType)
    assert operation.type.parameters == analysis["symbols"]["add"].type.parameters
