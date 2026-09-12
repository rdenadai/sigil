from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_super_method_call() -> None:
    source = dedent(
        """
        class Base:
            fn get(self) -> int32:
                return 1

        class Child(Base):
            override fn get(self) -> int32:
                return super.get()

        fn main() -> None:
            let child: Child = Child()
            let value: int32 = child.get()
        """
    )
    tokens = Lexer("super.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call i32 @"Base.get"' in ir_text
