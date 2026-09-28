from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_preserves_base_field_prefix_in_subclass_layout() -> None:
    source = dedent(
        """
        class Base:
            base_value: int32 = 1

        class Child(Base):
            child_value: int32 = 2

        fn main() -> None:
            let child: Child = Child()
        """
    )
    tokens = Lexer("inherited_fields.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert '%"sigil.class.Base" = type {i64, %"sigil.vtable.Base"*, i64, i32}' in ir_text
    assert '%"sigil.class.Child" = type {i64, %"sigil.vtable.Child"*, i64, i32, i32}' in ir_text
