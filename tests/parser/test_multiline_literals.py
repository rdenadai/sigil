"""Multiline collection and record literals preserve expression boundaries."""

from src.lexer import Lexer
from src.parser import Parser


def test_multiline_literals_with_comments_and_nested_values():
    source = """fn main() -> None:
    let values = [
        1,
        # a comment
        2,
    ]
    let mapping = {
        'a': [1,
              2],
        'b': [3],
    }
    let point = Point {
        x: 1,
        y: 2,
    }
    print(values)
"""
    tokens = Lexer(filename="test.sl", lines=source.splitlines()).tokenize()
    Parser(tokens).parse()
