"""The runtime calls that enum values need, for docs/examples/03-advanced/15g-enums.sl."""

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser

SHAPE = "enum Shape:\n    Circle { radius: int32 }\n    Empty\n\n"


def _generate(source: str) -> str:
    tokens = Lexer("enums.sl", source.splitlines()).tokenize()
    return CodeGenerator(SemanticAnalyzer(Parser(tokens).parse()).analyze()).generate()


def test_a_variant_without_fields_allocates_nothing() -> None:
    ir_text = _generate(SHAPE + "fn main() -> None:\n    let shape = Shape.Empty\n")

    assert "sigil_enum_new" not in ir_text


def test_a_variant_with_fields_is_one_cell() -> None:
    ir_text = _generate(SHAPE + "fn main() -> None:\n    let shape = Shape.Circle { radius: 1 }\n")

    assert ir_text.count("call i8* @sigil_enum_new(") + ir_text.count('call i8* @"sigil_enum_new"(') == 1
    assert 'call void @"sigil_enum_release"' in ir_text


def test_a_program_without_enums_does_not_mention_them() -> None:
    ir_text = _generate("record Point:\n    x: int32\n\nfn main() -> None:\n    print(Point { x: 1 })\n")

    assert "sigil_enum" not in ir_text
