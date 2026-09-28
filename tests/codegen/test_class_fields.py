from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_class_field_layout_and_access() -> None:
    source = dedent(
        """
        class Counter:
            value: int32 = 0

            fn get(self) -> int32:
                return self.value

        fn main() -> None:
            let counter: Counter = Counter()
            let value: int32 = counter.get()
        """
    )
    tokens = Lexer("class_fields.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert '%"sigil.class.Counter" = type {i64, %"sigil.vtable.Counter"*, i64, i32}' in ir_text
    assert 'call i8* @"malloc"' in ir_text
    assert "store i32 0" in ir_text
    assert 'call void @"sigil_class_release"' in ir_text
    assert 'getelementptr inbounds %"sigil.class.Counter"' in ir_text
