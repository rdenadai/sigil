from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_integer_union_injection() -> None:
    source = dedent(
        """
        fn main() -> None:
            let value: Union[int32, int64] = 42
        """
    )
    tokens = Lexer("union_codegen.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert "store {i8, i64}" in ir_text
