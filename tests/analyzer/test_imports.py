from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    ast = Parser(Lexer("imports.sl", dedent(source).splitlines()).tokenize()).parse()
    return SemanticAnalyzer(ast).analyze()


def test_known_module_import_is_registered() -> None:
    result = analyze(
        """
        import stdlib.math

        fn main() -> None:
            let value: int32 = 4
        """
    )

    assert "stdlib" in result["symbols"]


def test_unknown_module_import_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            import missing.pkg
            """
        )

    assert any("Unknown module" in str(item) for item in error.value.exceptions)


def test_from_import_binds_selected_names_and_aliases() -> None:
    result = analyze(
        """
        from math import sqrt as root
        """
    )

    assert result["symbols"]["root"].name == "sqrt"
