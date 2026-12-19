from textwrap import dedent

import pytest
from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_reports_captured_lambda_boundary() -> None:
    source = dedent(
        """
        fn main() -> None:
            let offset: int32 = 1
            let operation = lambda x: int32 -> int32 => x + offset
            let value: int32 = operation(2)
        """
    )
    tokens = Lexer("captured_lambda.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()

    ir_text = CodeGenerator(analysis).generate()

    assert 'define i32 @"lambda.0"(i8*' in ir_text
    assert "insertvalue {i32 (i8*, i32)*, i8*}" in ir_text
    assert 'call i32 %"closure_function.1"(i8*' in ir_text
    assert 'call void @"sigil_closure_release"' in ir_text


def test_codegen_allocates_capture_payload_from_its_llvm_type() -> None:
    source = dedent(
        """
        fn main() -> None:
            let offset: int32 = 1
            let operation: Callable[int32, int32] = lambda value: int32 -> int32 => value + offset
            let value: int32 = operation(2)
        """
    )
    tokens = Lexer("typed_capture_payload.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call i8* @"sigil_closure_alloc"(i64 %"closure_payload_size", void (i8*)*' in ir_text
    assert "mul i64" not in ir_text


def test_codegen_addresses_closure_destructor_through_typed_header() -> None:
    source = dedent(
        """
        fn main() -> None:
            let offset: int32 = 1
            let operation: Callable[int32, int32] = lambda value: int32 -> int32 => value + offset
            let value: int32 = operation(2)
        """
    )
    tokens = Lexer("typed_closure_header.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call i8* @"sigil_closure_alloc"' in ir_text
    assert "getelementptr {i64, i8*}" not in ir_text


def test_codegen_invokes_callable_captured_by_lambda() -> None:
    source = dedent(
        """
        fn apply(operation: Callable[int32, int32], value: int32) -> int32:
            let wrapper: Callable[int32, int32] = lambda item: int32 -> int32 => operation(item)
            return wrapper(value)

        fn increment(value: int32) -> int32:
            return value + 1

        fn main() -> None:
            let value: int32 = apply(increment, 41)
        """
    )
    tokens = Lexer("captured_callable.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call i32 %"closure_function"(i8* %"closure_environment", i32 %"item.1")' in ir_text


def test_codegen_nested_lambda_captures_outer_capture() -> None:
    source = dedent(
        """
        fn make(offset: int32) -> Callable[int32, Callable[int32, int32]]:
            return lambda value: int32 => (lambda item: int32 -> int32 => item + value + offset)
        """
    )
    tokens = Lexer("nested_captured_lambda.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'define {i32 (i8*, i32)*, i8*} @"lambda.0"' in ir_text
    assert 'define i32 @"lambda.1"' in ir_text
    assert 'getelementptr %"sigil.env.lambda.0"' in ir_text


def test_codegen_narrows_captured_names_in_local_functions() -> None:
    """A local function reads a captured Option or union narrowed by `is` (docs/examples/03-advanced/15f-union-patterns.sl)."""
    source = dedent(
        """
        fn main() -> None:
            let label: Option[string] = `first-{1}`
            let mixed: Union[int32, string] = `m{2}`
            fn lens() -> int64:
                if label is string:
                    return len(label)
                return -1
            fn which() -> string:
                if mixed is string:
                    return mixed
                return 'int'
            fn outer() -> int64:
                fn inner() -> int64:
                    if label is string:
                        return len(label)
                    return 0
                return inner()
            print(lens())
            print(which())
            print(outer())
        """
    )
    tokens = Lexer("captured_narrowing.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()

    binding.parse_assembly(CodeGenerator(analysis).generate()).verify()


def test_analyzer_rejects_lambda_capturing_class_receiver() -> None:
    source = dedent(
        """
        class Box:
            value: int32 = 41

            fn operation() -> Callable[int32]:
                return lambda => self.value

        fn main() -> int32:
            let box: Box = Box()
            let operation: Callable[int32] = box.operation()
            return operation()
        """
    )
    tokens = Lexer("captured_self_lambda.sl", source.splitlines()).tokenize()
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(Parser(tokens).parse()).analyze()
    assert any("uncollectable cycle" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_lambda_capturing_receiver_alias() -> None:
    source = dedent(
        """
        class Box:
            value: int32 = 41

            fn operation() -> Callable[int32]:
                let alias: Box = self
                return lambda => alias.value
        """
    )
    tokens = Lexer("captured_self_alias_lambda.sl", source.splitlines()).tokenize()
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(Parser(tokens).parse()).analyze()
    assert any("uncollectable cycle" in str(item) for item in error.value.exceptions)
