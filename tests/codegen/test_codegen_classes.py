from textwrap import dedent

from llvmlite import binding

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


def test_codegen_lowers_implicit_none_class_method_return() -> None:
    source = dedent(
        """
        class Counter:
            value: int32 = 0

            fn increment(self, by: int32) -> None:
                self.value := self.value + by

        fn main() -> None:
            let counter: Counter = Counter()
            counter.increment(1)
        """
    )
    tokens = Lexer("void-method.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert 'define void @"Counter.increment"' in ir_text
    method_body = ir_text.split('define void @"Counter.increment"', 1)[1].split("}\n", 1)[0]
    assert "ret void" in method_body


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


def test_codegen_specializes_typed_callable_default_in_generic_class() -> None:
    source = dedent(
        """
        class Box[T]:
            operation: Callable[T, T] = lambda value: T -> T => value

            fn get() -> Callable[T, T]:
                return self.operation

        fn main() -> int32:
            let box: Box[int32] = Box[int32]()
            let operation: Callable[int32, int32] = box.get()
            return operation(41)
        """
    )
    analysis = SemanticAnalyzer(
        Parser(Lexer("generic-callable-default.sl", source.splitlines()).tokenize()).parse()
    ).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'define i32 @"lambda.0"(i8*' in ir_text
    assert 'insertvalue {i32 (i8*, i32)*, i8*} zeroinitializer, i32 (i8*, i32)* @"lambda.0"' in ir_text


def test_codegen_lowers_callable_class_default_defined_after_class() -> None:
    source = dedent(
        """
        class Box:
            operation: Callable[int32, int32] = increment

            fn get() -> Callable[int32, int32]:
                return self.operation

        fn increment(value: int32) -> int32:
            return value + 1

        fn main() -> int32:
            let box: Box = Box()
            let operation: Callable[int32, int32] = box.get()
            return operation(41)
        """
    )
    analysis = SemanticAnalyzer(
        Parser(Lexer("callable-class-default.sl", source.splitlines()).tokenize()).parse()
    ).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'insertvalue {i32 (i8*, i32)*, i8*} zeroinitializer, i32 (i8*, i32)* @"sigil__increment"' in ir_text


def test_codegen_lowers_generic_nested_field_types() -> None:
    source = dedent(
        """
        class Box[T]:
            values: list[T]

            fn new(values: list[T]):
                self.values = values

        fn main() -> None:
            let values: list[int32] = [1, 2]
            let box: Box[int32] = Box[int32](values)
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("generic-nested.sl", source.splitlines()).tokenize()).parse()).analyze()
    CodeGenerator(analysis).generate()


def test_codegen_lowers_generic_method_dispatch() -> None:
    source = dedent(
        """
        class Box[T]:
            value: T

            fn new(value: T):
                self.value = value

            fn get(self) -> T:
                return self.value

        fn main() -> None:
            let box: Box[int32] = Box[int32](42)
            let value: int32 = box.get()
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("generic-method.sl", source.splitlines()).tokenize()).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'define i32 @"Box.int32.get"' in ir_text


def test_codegen_monomorphizes_generic_method() -> None:
    source = dedent(
        """
        class Box[T]:
            value: T

            fn new(value: T):
                self.value = value

            fn convert[U](value: U) -> U:
                return value

        fn main() -> None:
            let box: Box[int32] = Box[int32](1)
            let value: string = box.convert('x')
        """
    )
    analysis = SemanticAnalyzer(
        Parser(Lexer("generic-method-specialized.sl", source.splitlines()).tokenize()).parse()
    ).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'define i8* @"Box.int32.convert.string"' in ir_text


def test_codegen_monomorphizes_generic_static_method() -> None:
    source = dedent(
        """
        class Convert:
            static fn identity[T](value: T) -> T:
                return value

        fn main() -> None:
            let value: string = Convert.identity('x')
        """
    )
    analysis = SemanticAnalyzer(
        Parser(Lexer("generic-static-method.sl", source.splitlines()).tokenize()).parse()
    ).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'define i8* @"Convert.identity.string"' in ir_text


def test_codegen_monomorphizes_inherited_generic_method() -> None:
    source = dedent(
        """
        class Base[T]:
            value: T

            fn new(value: T):
                self.value = value

            fn convert[U](value: U) -> U:
                return value

        class Child[V](Base[V]):
            fn new(value: V):
                super(value=value)

        fn main() -> None:
            let child: Child[int32] = Child[int32](1)
            let value: string = child.convert('x')
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("inherited-generic.sl", source.splitlines()).tokenize()).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'define i8* @"Child.int32.convert.string"' in ir_text


def test_codegen_lowers_generic_calls_inside_generic_methods() -> None:
    source = dedent(
        """
        fn identity[T](value: T) -> T:
            return value

        class Box[T]:
            fn new():
                return self

            fn convert[U](value: U) -> U:
                return identity(value)

        fn main() -> None:
            let box: Box[int32] = Box[int32]()
            let value: string = box.convert('x')
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("nested-generic.sl", source.splitlines()).tokenize()).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'define i8* @"sigil__identity.string"' in ir_text


def test_codegen_handles_recursive_generic_layouts() -> None:
    source = dedent(
        """
        class Node[T]:
            next: Option[Node[T]]

        fn main() -> None:
            let node: Node[int32] = Node[int32]()
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("recursive-generic.sl", source.splitlines()).tokenize()).parse()).analyze()

    CodeGenerator(analysis).generate()


def test_codegen_lowers_parameterized_inherited_layout_method_and_constructor() -> None:
    source = dedent(
        """
        class Base[T]:
            value: T

            fn new(value: T):
                self.value = value

            fn get(self) -> T:
                return self.value

        class Child[U](Base[U]):
            fn new(value: U):
                super(value)

        fn main() -> None:
            let child: Child[int32] = Child[int32](42)
            let value: int32 = child.get()
        """
    )
    analysis = SemanticAnalyzer(
        Parser(Lexer("generic-inheritance.sl", source.splitlines()).tokenize()).parse()
    ).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert '%"sigil.class.Child.int32" = type {i64, %"sigil.vtable.Child.int32"*, i64, i32}' in ir_text
    assert 'define %"sigil.class.Child.int32"* @"Child.int32.new"' in ir_text
    assert 'define i32 @"Child.int32.get"' in ir_text


def test_codegen_lowers_concrete_inherited_generic_layout_method_and_constructor() -> None:
    source = dedent(
        """
        class Base[T]:
            value: T

            fn new(value: T):
                self.value = value

            fn get(self) -> T:
                return self.value

        class IntChild(Base[int32]):
            fn new(value: int32):
                super(value)

        fn main() -> None:
            let child: IntChild = IntChild(42)
            let value: int32 = child.get()
        """
    )
    analysis = SemanticAnalyzer(
        Parser(Lexer("concrete-inheritance.sl", source.splitlines()).tokenize()).parse()
    ).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert '%"sigil.class.IntChild" = type {i64, %"sigil.vtable.IntChild"*, i64, i32}' in ir_text
    assert 'define %"sigil.class.IntChild"* @"IntChild.new"' in ir_text
    assert 'define i32 @"IntChild.get"' in ir_text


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
