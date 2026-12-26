import re
from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_string_literal_to_global_constant() -> None:
    source = dedent(
        """
        fn main() -> None:
            let value: string = 'hello'
            let same: string = 'hello'
        """
    )
    tokens = Lexer("strings.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    # Bytes, characters, a count that says "never counted", and bytes that are a constant.
    cells = re.findall(r"= private constant \{[^}]*\} \{.*, i64 5, i64 5, i64 0, i8 0\}", ir_text)
    assert len(cells) == 1, ir_text
    assert "sigil_string_new" not in ir_text


def test_codegen_lowers_char_literal_to_unicode_scalar() -> None:
    source = dedent(
        """
        fn main() -> None:
            let value: char = c'🙂'
            print(value)
        """
    )
    tokens = Lexer("chars.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert "sigil_print_char" in ir_text
    assert "128578" in ir_text


def test_analyzer_rejects_surrogate_char_literal() -> None:
    source = dedent(
        """
        fn main() -> None:
            let value: char = c'\\u{D800}'
        """
    )
    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(Parser(Lexer("chars.sl", source.splitlines()).tokenize()).parse()).analyze()
