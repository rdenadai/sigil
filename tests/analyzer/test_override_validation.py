from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


def test_incompatible_override_signature_is_rejected() -> None:
    source = """
    class Base:
        fn get(self) -> int32:
            return 1

    class Child(Base):
        fn get(self) -> float32:
            return 1.0
    """
    with pytest.raises(Exception) as error:
        SemanticAnalyzer(Parser(Lexer("override.sl", dedent(source).splitlines()).tokenize()).parse()).analyze()

    assert "incompatible signature" in str(error.value)


def test_override_keyword_marks_compatible_method() -> None:
    source = """
    class Base:
        fn get(self) -> int32:
            return 1

    class Child(Base):
        override fn get(self) -> int32:
            return 2
    """
    result = SemanticAnalyzer(Parser(Lexer("override.sl", dedent(source).splitlines()).tokenize()).parse()).analyze()

    assert result["symbols"]["Child"].methods["get"]


def test_override_keyword_requires_inherited_method() -> None:
    source = """
    class Child:
        override fn get(self) -> int32:
            return 2
    """
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(Parser(Lexer("override.sl", dedent(source).splitlines()).tokenize()).parse()).analyze()
    assert any(
        "'override' is only valid on a method that overrides an inherited method; 'get' does not" in str(item)
        for item in error.value.exceptions
    )


def test_inherited_method_requires_override_keyword() -> None:
    source = """
    class Base:
        fn get(self) -> int32:
            return 1

    class Child(Base):
        fn get(self) -> int32:
            return 2
    """
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(Parser(Lexer("override.sl", dedent(source).splitlines()).tokenize()).parse()).analyze()
    assert any(
        "Method 'get' overrides an inherited method and requires 'override'" in str(item)
        for item in error.value.exceptions
    )


def test_override_parameter_names_must_match() -> None:
    source = """
    class Base:
        fn get(self, value: int32) -> int32:
            return value

    class Child(Base):
        override fn get(self, other: int32) -> int32:
            return other
    """
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(
            Parser(Lexer("override_parameter_name.sl", dedent(source).splitlines()).tokenize()).parse()
        ).analyze()

    assert any("incompatible signature" in str(item) for item in error.value.exceptions)
