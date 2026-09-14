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


def test_codegen_constructor_allocates_and_returns_self_implicitly() -> None:
    source = dedent(
        """
        class Counter:
            value: int32

            fn new(value: int32):
                self.value = value

        fn main():
            let counter: Counter = Counter(42)
        """
    )
    tokens = Lexer("implicit.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'define %"sigil.class.Counter"* @"Counter.new"(i32' in ir_text
    assert 'call %"sigil.class.Counter"* @"Counter.new"(i32 42)' in ir_text


def test_codegen_monomorphizes_generic_class_constructor_and_field_read() -> None:
    source = dedent(
        """
        class Box[T]:
            value: T

            fn new(value: T):
                self.value = value

        fn main() -> None:
            let box: Box[int32] = Box[int32](42)
            let value: int32 = box.value
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("generic-class.sl", source.splitlines()).tokenize()).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert '%"sigil.class.Box.int32" = type' in ir_text
    assert 'define %"sigil.class.Box.int32"* @"Box.int32.new"(i32' in ir_text
    assert 'call %"sigil.class.Box.int32"* @"Box.int32.new"(i32 42)' in ir_text
    assert "load i32, i32*" in ir_text


def test_codegen_lowers_super_into_parent_initialization_without_second_allocation() -> None:
    source = dedent(
        """
        class Person:
            name: string = 'Unknown'

            fn new(name: string):
                self.name := name

        class Employee(Person):
            department: string

            fn new(department: string):
                super('R&D')
                self.department = department

        fn main():
            let employee: Employee = Employee('Engineering')
        """
    )
    tokens = Lexer("super.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call %"sigil.class.Person"* @"Person.__construct"' in ir_text
    assert 'call %"sigil.class.Employee"* @"Employee.new"' in ir_text


def test_codegen_inserts_super_defaults_when_source_omits_super() -> None:
    source = dedent(
        """
        class Person:
            name: string = 'Unknown'

            fn new(name: string):
                self.name := name

        class Employee(Person):
            department: string

            fn new(department: string):
                self.department = department

        fn main():
            let employee: Employee = Employee('Engineering')
        """
    )
    tokens = Lexer("implicit-super.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call %"sigil.class.Person"* @"Person.__construct"' in ir_text


def test_codegen_does_not_reinitialize_managed_default_for_base_without_constructor() -> None:
    source = dedent(
        """
        class Item:
            value: int32

            fn new(value: int32):
                self.value = value

        class Base:
            item: Option[Item] = Item(1)

        class Child(Base):
            marker: int32

            fn new(marker: int32):
                self.marker = marker

        fn main():
            let child: Child = Child(42)
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("managed-default.sl", source.splitlines()).tokenize()).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert ir_text.count('call %"sigil.class.Item"* @"Item.new"') == 1


def test_codegen_lowers_bare_constructor_return_to_self() -> None:
    source = dedent(
        """
        class Counter:
            value: int32

            fn new(value: int32):
                self.value = value
                return
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("bare-return.sl", source.splitlines()).tokenize()).parse()).analyze()

    assert 'ret %"sigil.class.Counter"*' in CodeGenerator(analysis).generate()


def test_codegen_initializes_option_field_in_synthesized_constructor() -> None:
    source = dedent(
        """
        class Counter:
            value: Option[int32]

        fn main():
            let counter: Counter = Counter()
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("option-default.sl", source.splitlines()).tokenize()).parse()).analyze()

    assert "i1 0" in CodeGenerator(analysis).generate()


def test_codegen_emits_vtable_with_multiple_methods() -> None:
    source = dedent(
        """
        class Counter:
            fn first() -> int32:
                return 1

            fn second() -> int32:
                return 2

        fn main() -> None:
            let counter: Counter = Counter()
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("vtable.sl", source.splitlines()).tokenize()).parse()).analyze()

    ir_text = CodeGenerator(analysis).generate()

    assert '%"sigil.vtable.Counter" = type {i8*, i8*, i8*}' in ir_text
