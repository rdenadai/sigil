from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str) -> SemanticAnalyzer:
    ast = Parser(Lexer(filename="declarations.sl", lines=dedent(source).splitlines()).tokenize()).parse()
    analyzer = SemanticAnalyzer(ast)
    analyzer.analyze()
    return analyzer


def test_typed_declaration_accepts_binary_expression() -> None:
    analyzer = analyze(
        """
        fn main() -> None:
            let value: int8 = 1 + 2
        """
    )

    assert analyzer.scopes[0].lookup("value").type == "INT8"


def test_identifier_rhs_type_mismatch_is_semantic_error() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let text: string = 'value'
                let number: int32 = text
            """
        )
    assert any(isinstance(item, TypeMismatchError) for item in error.value.exceptions)


def test_undefined_identifier_rhs_is_semantic_error_not_key_error() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let value: int32 = missing
            """
        )
    assert any(
        isinstance(item, SemanticError) and "Undefined variable 'missing'" in str(item)
        for item in error.value.exceptions
    )


@pytest.mark.parametrize(
    "kind",
    ["Box", "P", "E", "T", "list[int32]", "map[string, int32]", "tuple[int32, string]", "array[int32, 3]"]
    + ["Union[int32, string]", "Result[int32, string]", "Option[Box]", "Callable[int32]", "Object"],
)
@pytest.mark.parametrize("word", ["let", "const"])
def test_a_declaration_says_that_its_value_is_missing(word: str, kind: str) -> None:
    with pytest.raises(ExceptionGroup) as raised:
        analyze(
            f"""
            class Box:
                n: int32 = 1
            record P:
                n: int32
            enum E:
                A
            fn work[T](x: T) -> None:
                {word} place: {kind}
            fn main() -> None:
                work(1)
            """
        )
    (error,) = raised.value.exceptions
    assert isinstance(error, TypeMismatchError)
    assert error.code == "E0300"
    assert error.message.startswith("'place' needs a value: a name of type ")
    assert error.help == ("Write `= None` to start without one" if kind == "Option[Box]" else None)
