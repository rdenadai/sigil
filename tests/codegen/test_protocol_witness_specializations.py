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
            fn get(self) -> Item:
                ...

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


def test_codegen_verifies_generic_class_self_protocol_specialization() -> None:
    source = dedent(
        """
        protocol Comparable:
            fn compare(self, other: Self) -> int32:
                ...

        class Box[T]:
            value: T

            fn new(value: T):
                self.value = value

            fn compare(self, other: Self) -> int32:
                return 0

        fn use(value: Comparable) -> int32:
            return value.compare(value)

        fn main() -> int32:
            return use(Box[int32](1))
        """
    )
    tokens = Lexer("protocol-self-specialization.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()


def test_class_methods_convert_classes_to_protocols() -> None:
    # docs/examples/03-advanced/16-protocols.sl: a method returns a class instance as a protocol value.
    source = dedent(
        """
        protocol Named:
            fn name(self) -> string

        class Tag[T]:
            pub value: T

            fn new(value: T):
                self.value = value

            pub fn name(self) -> string:
                return 'tag'

            pub fn named(self) -> Named:
                return self

        fn tag[T](value: T) -> Named:
            return Tag[T](value)

        class Factory:
            pub items: list[Named] = []

            pub fn make(self) -> Named:
                self.items.append(Tag[int32](1))
                return tag('x')

        fn main() -> None:
            print(Factory().make().name())
            print(Tag[int32](2).named().name())
        """
    )
    tokens = Lexer("protocol-methods.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    llvm_module = binding.parse_assembly(CodeGenerator(analysis).generate())

    llvm_module.verify()
    witnesses = {value.name for value in llvm_module.global_variables if value.name.startswith("sigil.witness.")}
    assert {name.split(".")[4] for name in witnesses} == {"int32", "string"}
