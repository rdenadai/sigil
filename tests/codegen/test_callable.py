from textwrap import dedent

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def test_codegen_lowers_named_callable_value_and_indirect_call() -> None:
    source = dedent(
        """
        fn add(left: int32, right: int32) -> int32:
            return left + right

        fn main() -> None:
            let operation: Callable[int32, int32, int32] = add
            let value: int32 = operation(1, 2)
        """
    )
    tokens = Lexer("callable_codegen.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'define i32 @"sigil__add"(i8*' in ir_text
    assert "insertvalue {i32 (i8*, i32, i32)*, i8*}" in ir_text
    assert 'call i32 %"closure_function"(i8* %"closure_environment", i32 1, i32 2)' in ir_text


def test_codegen_passes_and_returns_typed_callable_values() -> None:
    source = dedent(
        """
        fn add(left: int32, right: int32) -> int32:
            return left + right

        fn apply(operation: Callable[int32, int32, int32], value: int32) -> int32:
            return operation(value, 1)

        fn factory() -> Callable[int32, int32, int32]:
            return add

        fn main() -> None:
            let first: int32 = apply(add, 2)
            let operation: Callable[int32, int32, int32] = factory()
            let second: int32 = operation(2, 1)
        """
    )
    tokens = Lexer("callable_hof_codegen.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'define i32 @"sigil__apply"(i8*' in ir_text
    assert 'define {i32 (i8*, i32, i32)*, i8*} @"sigil__factory"(i8*' in ir_text
    assert "extractvalue {i32 (i8*, i32, i32)*, i8*}" in ir_text
    assert 'call i32 %"closure_function"(i8* %"closure_environment", i32 %"value.1", i32 1)' in ir_text


def test_codegen_wraps_named_callable_in_option_return_abi() -> None:
    source = dedent(
        """
        fn add(value: int32) -> int32:
            return value + 1

        fn factory() -> Option[Callable[int32, int32]]:
            return add
        """
    )
    tokens = Lexer("option_callable_return.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    factory_ir = ir_text.split('define {i1, {i32 (i8*, i32)*, i8*}} @"sigil__factory"', 1)[1]
    assert "insertvalue {i1, {i32 (i8*, i32)*, i8*}}" in factory_ir
    assert "i1 1" in factory_ir


def test_codegen_wraps_lambda_in_option_return_abi() -> None:
    source = dedent(
        """
        fn factory() -> Option[Callable[int32, int32]]:
            return lambda value: int32 -> int32 => value + 1
        """
    )
    tokens = Lexer("option_lambda_return.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    factory_ir = ir_text.split('define {i1, {i32 (i8*, i32)*, i8*}} @"sigil__factory"', 1)[1]
    assert "insertvalue {i1, {i32 (i8*, i32)*, i8*}}" in factory_ir
    assert "i1 1" in factory_ir


def test_codegen_calls_closure_allocator_for_captured_lambda() -> None:
    source = dedent(
        """
        fn factory(offset: int32) -> Callable[int32, int32]:
            return lambda value: int32 -> int32 => value + offset
        """
    )
    tokens = Lexer("closure_allocator.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call i8* @"sigil_closure_alloc"(i64 %"closure_payload_size", void (i8*)*' in ir_text
    assert 'call i8* @"malloc"' not in ir_text


def test_codegen_owns_callable_parameters_and_returned_locals() -> None:
    source = dedent(
        """
        fn make(offset: int32) -> Callable[int32, int32]:
            let operation: Callable[int32, int32] = lambda value: int32 -> int32 => value + offset
            return operation

        fn apply(operation: Callable[int32, int32], value: int32) -> int32:
            return operation(value)

        fn main() -> None:
            let operation: Callable[int32, int32] = make(1)
            let first: int32 = apply(operation, 41)
            let second: int32 = apply(operation, 40)
        """
    )
    tokens = Lexer("callable_ownership.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert ir_text.count('call void @"sigil_closure_retain"') >= 2
    assert ir_text.count('call void @"sigil_closure_release"') >= 2


def test_codegen_releases_callable_created_in_branch() -> None:
    source = dedent(
        """
        fn main() -> None:
            let flag: bool = true
            if flag:
                let operation: Callable[int32, int32] = lambda value: int32 -> int32 => value + 1
                operation(41)
        """
    )
    tokens = Lexer("callable_cleanup.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    assert 'call void @"sigil_closure_release"' in ir_text


def test_codegen_releases_callable_parameter_after_returning_it() -> None:
    source = dedent(
        """
        fn keep(operation: Callable[int32, int32]) -> Callable[int32, int32]:
            return operation
        """
    )
    tokens = Lexer("callable_return_cleanup.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    function_ir = ir_text.split('define {i32 (i8*, i32)*, i8*} @"sigil__keep"', 1)[1]
    assert function_ir.count('call void @"sigil_closure_release"') == 1


def test_codegen_releases_callable_lambda_parameter_after_returning_it() -> None:
    source = dedent(
        """
        fn make() -> Callable[Callable[int32, int32], Callable[int32, int32]]:
            return lambda operation => operation
        """
    )
    tokens = Lexer("callable_lambda_return_cleanup.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    lambda_ir = ir_text.split('define {i32 (i8*, i32)*, i8*} @"lambda.0"', 1)[1]
    assert lambda_ir.count('call void @"sigil_closure_release"') == 1


def test_codegen_extracts_option_callable_environment_for_ownership() -> None:
    source = dedent(
        """
        fn increment(value: int32) -> int32:
            return value + 1

        fn clear(operation: Option[Callable[int32, int32]]) -> int32:
            return 0

        """
    )
    tokens = Lexer("option_callable_ownership.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    ir_text = CodeGenerator(analysis).generate()

    clear_ir = ir_text.split('define i32 @"sigil__clear"', 1)[1]
    assert "extractvalue {i1, {i32 (i8*, i32)*, i8*}}" in clear_ir
    assert 'call void @"sigil_closure_release"(i8* %"option_payload"' not in clear_ir
    assert 'call void @"sigil_closure_release"(i8* %"option_callable_environment_to_release"' in clear_ir
