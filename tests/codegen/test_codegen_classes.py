from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_direct_method_dispatch_for_handle_class() -> None:
    source = dedent(
        """
        class Counter:
            fn ping(self) -> int32:
                return 1

        fn main() -> None:
            let counter: Counter = Counter()
            let value: int32 = counter.ping()
        """
    )
    tokens = Lexer("classes.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'define i32 @"Counter.ping"' in ir_text
    assert 'call i32 %"virtual_method"' in ir_text


def test_codegen_lowers_static_method_without_receiver() -> None:
    source = dedent(
        """
        class Math:
            static fn identity(value: int32) -> int32:
                return value

        fn main() -> None:
            let value: int32 = Math.identity(1)
        """
    )
    tokens = Lexer("static.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'define i32 @"Math.identity"(i32' in ir_text
    assert 'call i32 @"Math.identity"(i32 1)' in ir_text
