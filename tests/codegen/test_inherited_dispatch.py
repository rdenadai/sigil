from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_resolves_inherited_method_through_mro() -> None:
    source = dedent(
        """
        class Base:
            fn get(self) -> int32:
                return 1

        class Child(Base):
            value: int32 = 0

        fn main() -> None:
            let child: Child = Child()
            let value: int32 = child.get()
        """
    )
    tokens = Lexer("inherited.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call i32 %"virtual_method"' in ir_text
