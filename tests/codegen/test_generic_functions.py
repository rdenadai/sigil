from pathlib import Path
from textwrap import dedent

from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.module_compiler import analyze_module_graph, compile_module_graph
from src.module_graph import load_module_graph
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
            pub count: int64 = 0
            pub items: list[T] = []

        fn make[T](x: T) -> int64:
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


def test_generic_class_method_calls_define_the_generic_functions_they_use(tmp_path: Path) -> None:
    # docs/examples/03-advanced/20-generics.sl: a method passes the class type parameter to a generic function.
    source = tmp_path / "main.sl"
    source.write_text("""fn pair[A, B](left: A, right: B) -> tuple[A, B]:
    return (left, right)

fn tagged[T](value: T) -> tuple[T, int32]:
    return pair(value, 1)

class Box[T]:
    value: T

    fn new(value: T):
        self.value = value

    fn get(self) -> tuple[T, int32]:
        return tagged(self.value)

    fn join[U](self, other: U) -> tuple[T, U]:
        return pair(self.value, other)

fn main() -> None:
    print(Box[int32](4).get())
    print(Box[string]('x').join(true))
""")
    ast = Parser(Lexer(source.name, source.read_text().splitlines()).tokenize()).parse()
    graph = load_module_graph(source, ast)
    llvm_module = binding.parse_assembly(compile_module_graph(graph, analyze_module_graph(graph)))
    llvm_module.verify()
    defined = {function.name for function in llvm_module.functions if not function.is_declaration}
    assert {
        "sigil__tagged.int32",
        "sigil__tagged.string",
        "sigil__pair.int32.int32",
        "sigil__pair.string.int32",
        "sigil__pair.string.bool",
    } <= defined


def test_generic_call_in_a_protected_block_is_specialized() -> None:
    # Coverage program: docs/examples/01-basics/07c-local-functions-captures-and-generics.sl.
    ir_text = generate(
        """
        fn wrap[T](value: T) -> Result[T, string]:
            return Ok(value)

        fn load[T](value: T) -> Result[T, string]:
            try:
                return Ok(try wrap(value))
            catch error:
                return Err(error)

        fn main() -> None:
            print(load(3) == Ok(3))
        """
    )

    assert 'define {i8, i32, i8*} @"sigil__wrap.int32"(' in ir_text
