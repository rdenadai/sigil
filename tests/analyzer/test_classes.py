from pathlib import Path

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


def test_documented_classes_example_analyzes() -> None:
    path = Path("docs/examples/02-intermediate/11-classes.sl")
    ast = Parser(Lexer(str(path), path.read_text().splitlines()).tokenize()).parse()

    result = SemanticAnalyzer(ast).analyze()

    assert result["body"]


def test_static_method_call_does_not_consume_receiver_parameter() -> None:
    source = """class Math:
    static fn identity(value: int32) -> int32:
        return value

fn main() -> None:
    let value: int32 = Math.identity(1)
"""
    ast = Parser(Lexer("static.sl", source.splitlines()).tokenize()).parse()

    result = SemanticAnalyzer(ast).analyze()

    assert result["diagnostics"] == []


def test_class_method_preserves_generic_return_type() -> None:
    source = """class Box:
    static fn empty() -> Option[int32]:
        return None

fn main() -> None:
    let value: Option[int32] = Box.empty()
"""
    ast = Parser(Lexer("generic_return.sl", source.splitlines()).tokenize()).parse()

    result = SemanticAnalyzer(ast).analyze()

    assert result["diagnostics"] == []


def test_instance_cannot_call_static_method() -> None:
    source = """class Math:
    static fn identity(value: int32) -> int32:
        return value

fn main() -> None:
    let math: Math = Math()
    let value: int32 = math.identity(1)
"""
    ast = Parser(Lexer("static_instance.sl", source.splitlines()).tokenize()).parse()

    with pytest.raises(ExceptionGroup) as excinfo:
        SemanticAnalyzer(ast).analyze()
    assert "must be called on its class" in str(excinfo.value.exceptions[0])
