from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_named_callable_value_and_indirect_call() -> None:
    source = dedent(
        """
        fn add(left: int32, right: int32) -> int32:
            return left + right

        fn main() -> None:
            let operation: Callable = add
            let value: int32 = operation(1, 2)
        """
    )
    tokens = Lexer("callable_codegen.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert "store i32 (i32, i32)* @\"add\"" in ir_text
    assert 'call i32 %"callable"(i32 1, i32 2)' in ir_text
