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
