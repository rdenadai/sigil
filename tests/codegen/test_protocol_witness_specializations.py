from textwrap import dedent

from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_emits_distinct_witnesses_for_structural_generic_specializations() -> None:
    source = dedent(
        """
        protocol Producer:
            type Item
            fn get(self) -> Item

        class Box[T]:
            value: T

            fn new(value: T):
                self.value = value

            fn get(self) -> T:
                return self.value

        fn read_int(value: Producer[Item=int32]) -> int32:
            return value.get()

        fn read_string(value: Producer[Item=string]) -> int32:
            value.get()
            return 1

        fn main() -> int32:
            read_string(Box[string]('value'))
            return read_int(Box[int32](41))
        """
    )
    tokens = Lexer("protocol-witnesses.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert "sigil.witness.Producer.Box.int32" in ir_text
    assert "sigil.witness.Producer.Box.string" in ir_text
