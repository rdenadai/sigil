from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import FunctionType
from src.lexer import Lexer
from src.parser import Parser


def test_function_typed_variable_can_be_called() -> None:
    source = dedent(
        """
        fn add(left: int32, right: int32) -> int32:
            return left + right

        fn main() -> None:
            let operation = add
            let value: int32 = operation(1, 2)
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("callable.sl", source.splitlines()).tokenize()).parse()).analyze()

    assert analysis["body"]


def test_callable_annotation_preserves_function_signature() -> None:
    source = dedent(
        """
        fn add(left: int32, right: int32) -> int32:
            return left + right

        fn main() -> None:
            let operation: Callable = add
            let value: int32 = operation(1, 2)
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("callable.sl", source.splitlines()).tokenize()).parse()).analyze()

    operation = next(scope.symbols["operation"] for scope in analysis["scopes"] if "operation" in scope.symbols)
    assert isinstance(operation.type, FunctionType)
    assert len(operation.type.parameters) == 2
    assert str(operation.type.returns) == "int32"
