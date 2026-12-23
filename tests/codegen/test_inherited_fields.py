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


def test_only_displaced_fields_look_up_their_offset() -> None:
    # docs/examples/02-intermediate/15-constructors-and-c3.sl: one base is a prefix of the subclass, the other is not.
    def body(ir_text: str, name: str) -> str:
        return ir_text.split(f'@"sigil__{name}"(', 1)[1].split("\n}", 1)[0]

    source = dedent(
        """
        class First:
            pub first: int32 = 1

        class Second:
            pub second: int32 = 2

        class Child(First):
            pub child: int32 = 3

        fn first(value: First) -> int32:
            return value.first

        fn second(value: Second) -> int32:
            return value.second
        """
    )
    several = source + "\nclass Both(First, Second):\n    pub both: int32 = 4\n"
    results = {}
    for name, text in {"single": source, "several": several}.items():
        tokens = Lexer("displaced.sl", text.splitlines()).tokenize()
        ir_text = CodeGenerator(SemanticAnalyzer(Parser(tokens).parse()).analyze()).generate()
        results[name] = ["sigil_class_field_offset" in body(ir_text, function) for function in ("first", "second")]

    assert results == {"single": [False, False], "several": [True, False]}
