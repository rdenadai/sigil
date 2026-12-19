from textwrap import dedent

from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def generate(source: str) -> str:
    tokens = Lexer("generic_functions_codegen.sl", dedent(source).splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    return CodeGenerator(analysis).generate()


def test_codegen_monomorphizes_generic_identity_and_pair() -> None:
    ir_text = generate(
        """
        fn identity[T](value: T) -> T:
            return value

        fn pair[T](left: T, right: T) -> T:
            return left

        fn main() -> None:
            let first: int32 = identity(41)
            let second: int32 = pair(first, 1)
        """
    )

    assert 'define i32 @"sigil__identity.int32"(i8*' in ir_text
    assert 'define i32 @"sigil__pair.int32"(i8*' in ir_text
    assert 'call i32 @"sigil__identity.int32"(i8* null, i32 41)' in ir_text
    assert 'call i32 @"sigil__pair.int32"(i8* null, i32 %"first.1", i32 1)' in ir_text


def test_codegen_specializes_nested_generic_calls() -> None:
    ir_text = generate(
        """
        fn identity[T](value: T) -> T:
            return value

        fn wrap[T](value: T) -> T:
            return identity(value)

        fn main() -> None:
            let value: int32 = wrap(41)
        """
    )

    assert 'call i32 @"sigil__identity.int32"(i8* null' in ir_text


def test_codegen_lowers_specialized_generic_function_value() -> None:
    ir_text = generate(
        """
        fn identity[T](value: T) -> T:
            return value

        fn main() -> None:
            let operation: Callable[int32, int32] = identity[int32]
            let value: int32 = operation(41)
        """
    )

    assert 'insertvalue {i32 (i8*, i32)*, i8*} zeroinitializer, i32 (i8*, i32)* @"sigil__identity.int32"' in ir_text


def test_codegen_does_not_collect_unresolved_generic_decorator_specialization() -> None:
    source = dedent(
        """
        fn register[T](value: ClassValue[T]) -> ClassValue[T]:
            return value

        @register
        class Box[U]:
            value: U

        fn main() -> None:
            print(0)
        """
    )
    tokens = Lexer("generic_decorators.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    generator = CodeGenerator(analysis)
    generator.generate()

    assert generator._generic_function_specializations("register") == {}


def test_codegen_monomorphizes_generic_function_value_inside_generic_function() -> None:
    ir_text = generate(
        """
        fn identity[T](value: T) -> T:
            return value

        fn apply[T](value: T) -> T:
            let operation: Callable[T, T] = identity[T]
            return operation(value)

        fn main() -> None:
            let value: int32 = apply(41)
        """
    )

    assert 'define i32 @"sigil__identity.int32"' in ir_text
    assert 'define i32 @"sigil__apply.int32"' in ir_text
    assert 'i32 (i8*, i32)* @"sigil__identity.int32"' in ir_text


def test_generic_body_constructs_one_class_layout_per_specialization() -> None:
    # docs/examples/03-advanced/20-generics.sl: generic classes built inside generic functions.
    ir_text = generate(
        """
        class Counter[T]:
            pub count: int32 = 0
            pub items: list[T] = []

        fn make[T](x: T) -> int32:
            let c = Counter[T]()
            c.items.append(x)
            return c.count + len(c.items)

        fn main() -> None:
            print(make(3))
            print(make('a'))
        """
    )

    binding.parse_assembly(ir_text).verify()
    assert "Counter.T" not in ir_text
