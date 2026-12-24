from textwrap import dedent

from llvmlite import binding
import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import CollectionType, INT32, ResultType, STRING
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def generate(source: str) -> str:
    tokens = Lexer("tagged.sl", dedent(source).splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    return CodeGenerator(analysis).generate()


def test_codegen_lowers_option_none_as_tagged_value() -> None:
    ir_text = generate("fn main() -> None:\n    let value: Option[int32] = None")

    assert "{i1, i32}" in ir_text
    assert "store {i1, i32}" in ir_text


def test_codegen_lowers_result_ok_as_tagged_value() -> None:
    ir_text = generate("fn main() -> None:\n    let value: Result[int32, int32] = Ok(7)")

    assert "{i8, i32, i32}" in ir_text
    assert "store {i8, i32, i32}" in ir_text


def test_codegen_lowers_result_ok_with_distinct_payload_types() -> None:
    ir_text = generate("fn main() -> None:\n    let value: Result[int32, string] = Ok(7)")

    assert "{i8, i32, i8*}" in ir_text


def test_codegen_coerces_composite_result_payload() -> None:
    ir_text = generate(
        """
        fn main() -> None:
            let value: Result[tuple[int64, list[int32]], string] = Ok((1, [1]))
        """
    )

    binding.parse_assembly(ir_text).verify()


def test_codegen_contextualizes_result_constructor_inside_option() -> None:
    ir_text = generate(
        """
        fn main() -> None:
            let value: Option[Result[int32, string]] = Ok(1)
        """
    )

    binding.parse_assembly(ir_text).verify()


def test_codegen_coerces_nested_result_inside_option() -> None:
    ir_text = generate(
        """
        fn source() -> Option[Result[int32, int32]]:
            return Ok(1)

        fn target() -> Option[Result[int64, int64]]:
            return source()
        """
    )

    binding.parse_assembly(ir_text).verify()


def test_codegen_lowers_result_err_with_distinct_payload_types() -> None:
    ir_text = generate("fn main() -> None:\n    let value: Result[int32, string] = Err('bad')")

    assert "{i8, i32, i8*}" in ir_text


def test_codegen_verifies_heterogeneous_result_module() -> None:
    ir_text = generate("fn main() -> None:\n    let value: Result[int32, string] = Err('bad')")

    binding.parse_assembly(ir_text).verify()


def test_codegen_compares_result_through_typeops() -> None:
    ir_text = generate(
        """
        fn main() -> None:
            let left: Result[int32, string] = Ok(1)
            let right: Result[int32, string] = Ok(1)
            let same: bool = left == right
        """
    )

    assert '"result_equal"' in ir_text
    binding.parse_assembly(ir_text).verify()


def test_codegen_contextualizes_result_constructor_in_comparison() -> None:
    ir_text = generate(
        """
        fn main() -> None:
            let value: Result[int32, string] = Ok(1)
            let same: bool = value == Ok(1)
        """
    )

    binding.parse_assembly(ir_text).verify()


def test_codegen_lowers_try_success_path() -> None:
    ir_text = generate(
        """
        fn parse_value() -> Result[int32, string]:
            return Ok(1)

        fn compute() -> Result[int32, string]:
            let value: int32 = try parse_value()
            return Ok(value)
        """
    )

    assert "try_success" in ir_text


def test_codegen_contextualizes_try_ok_constructor() -> None:
    ir_text = generate(
        """
        fn compute() -> Result[int32, string]:
            let value: int32 = try Ok(1)
            return Ok(value)
        """
    )

    assert "try_success" in ir_text
    binding.parse_assembly(ir_text).verify()


def test_codegen_lowers_try_error_path_to_enclosing_result() -> None:
    ir_text = generate(
        """
        fn parse_value() -> Result[int32, string]:
            return Err('bad')

        fn compute() -> Result[int32, string]:
            let value: int32 = try parse_value()
            return Ok(value)
        """
    )

    assert "try_error" in ir_text
    binding.parse_assembly(ir_text).verify()


def test_codegen_allows_discarded_try_expression_statement() -> None:
    ir_text = generate(
        """
        fn parse_value() -> Result[int32, string]:
            return Err('bad')

        fn compute() -> Result[int32, string]:
            try parse_value()
            return Ok(1)
        """
    )

    assert "try_error" in ir_text
    binding.parse_assembly(ir_text).verify()


def test_codegen_allows_discarded_try_of_none_result() -> None:
    """A `try` statement on Result[None, E] (docs/examples/03-advanced/17-result-and-try.sl)."""
    ir_text = generate(
        """
        fn check() -> Result[None, PipelineError]:
            return Ok(None)

        fn show(value: int32) -> None:
            print(value)

        fn helper() -> Result[None, PipelineError]:
            try check()
            return Ok(None)

        fn main() -> Result[None, PipelineError]:
            try check()
            try helper()
            try iter([1, 2]) |> each(show)
            return Ok(None)
        """
    )

    binding.parse_assembly(ir_text).verify()


def test_codegen_wraps_successful_try_value_in_result_lambda() -> None:
    ir_text = generate(
        """
        fn parse_value() -> Result[int32, string]:
            return Ok(1)

        fn main() -> None:
            let operation: Callable[int32, Result[int32, string]] = lambda value: int32 -> Result[int32, string] => try parse_value()
        """
    )

    assert "try_error" in ir_text
    binding.parse_assembly(ir_text).verify()


def test_codegen_coerces_successful_try_value_in_result_lambda() -> None:
    ir_text = generate(
        """
        fn parse_value() -> Result[int32, string]:
            return Ok(1)

        fn main() -> None:
            let operation: Callable[int32, Result[int64, string]] = lambda value: int32 -> Result[int64, string] => try parse_value()
        """
    )

    assert "try_error" in ir_text
    binding.parse_assembly(ir_text).verify()


def test_codegen_releases_managed_lambda_parameter_on_try_error() -> None:
    ir_text = generate(
        """
        fn parse_value() -> Result[int32, string]:
            return Err('bad')

        fn main() -> None:
            let operation: Callable[list[int32], Result[int32, string]] = lambda values: list[int32] -> Result[int32, string] => try parse_value()
        """
    )

    lambda_ir = ir_text.split('define {i8, i32, i8*} @"lambda.0"', 1)[1]
    assert 'call void @"sigil_list_release"' in lambda_ir
    binding.parse_assembly(ir_text).verify()


def test_codegen_dispatches_result_ownership_by_active_tag() -> None:
    ir_text = generate(
        """
        fn main() -> None:
            let value: Result[list[int32], string] = Ok([1])
            let copy: Result[list[int32], string] = value
        """
    )

    assert "retain_result_success" in ir_text
    assert "release_result_success" in ir_text
    binding.parse_assembly(ir_text).verify()


def test_typeops_supports_heterogeneous_result() -> None:
    tokens = Lexer("tagged.sl", ["fn main() -> None:", "    return"]).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    generator = CodeGenerator(analysis)

    generator._type_ops_descriptor(ResultType(INT32, STRING))

    binding.parse_assembly(str(generator.module)).verify()


def test_typeops_dispatches_managed_result_arm() -> None:
    tokens = Lexer("tagged.sl", ["fn main() -> None:", "    return"]).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    generator = CodeGenerator(analysis)

    generator._type_ops_descriptor(ResultType(INT32, CollectionType("list", INT32)))

    module_ir = str(generator.module)
    assert 'call void @"sigil_list_release"' in module_ir
    binding.parse_assembly(module_ir).verify()


def test_codegen_supports_unit_result_payload() -> None:
    ir_text = generate("fn main() -> None:\n    let value: Result[None, string] = Ok(None)")

    binding.parse_assembly(ir_text).verify()


def test_codegen_allows_result_main() -> None:
    ir_text = generate(
        """
        fn main() -> Result[None, PipelineError]:
            return Ok(None)
        """
    )

    assert 'define i32 @"main"()' in ir_text


def test_codegen_converts_result_main_return_inside_conditional() -> None:
    ir_text = generate(
        """
        fn main() -> Result[None, PipelineError]:
            if true:
                return Ok(None)
            else:
                return Ok(None)
        """
    )

    binding.parse_assembly(ir_text).verify()


def test_codegen_supports_try_in_result_main() -> None:
    ir_text = generate(
        """
        fn source() -> Result[int32, PipelineError]:
            return Ok(1)

        fn main() -> Result[None, PipelineError]:
            let value: int32 = try source()
            return Ok(None)
        """
    )

    binding.parse_assembly(ir_text).verify()


def test_codegen_loop_exit_inside_try_skips_finally() -> None:
    """A break or continue whose loop is inside the try leaves the try alone.

    Coverage program: docs/examples/03-advanced/17-result-and-try.sl.
    """
    ir_text = generate(
        """
        fn main() -> None:
            try:
                for i in range(3):
                    if i == 0:
                        continue
                    break
            finally:
                print('finally')
        """
    )

    binding.parse_assembly(ir_text).verify()
    assert "try_break_finally" not in ir_text
    assert "try_continue_finally" not in ir_text


def test_codegen_loop_exit_through_try_without_finally_runs_outer_finally() -> None:
    """An exit that leaves a try/finally runs it, even from a nested try without one."""
    ir_text = generate(
        """
        fn run() -> Result[int32, string]:
            for i in range(3):
                try:
                    try:
                        break
                    catch Err(error):
                        print(error)
                finally:
                    print('finally')
            return Ok(0)
        """
    )

    binding.parse_assembly(ir_text).verify()
    assert "try_break_finally" in ir_text


def test_codegen_recovers_try_error_in_catch_handler() -> None:
    ir_text = generate(
        """
        fn compute() -> Result[int32, string]:
            try:
                let value: int32 = try Err('bad')
                return Ok(value)
            catch Err(error):
                return Ok(0)
        """
    )

    binding.parse_assembly(ir_text).verify()
    assert "try_catch" in ir_text


def test_codegen_runs_finally_on_normal_try_exit() -> None:
    ir_text = generate(
        """
        fn compute() -> Result[int32, string]:
            let value: int32 = 1
            try:
                value := 2
            finally:
                let finished: string = 'yes'
            return Ok(value)
        """
    )

    binding.parse_assembly(ir_text).verify()
    assert "try_finally" in ir_text


def test_try_retains_borrowed_result_error_before_local_cleanup() -> None:
    ir_text = generate(
        """
        fn parse_value() -> Result[int32, list[int32]]:
            return Err([1])

        fn compute() -> Result[int32, list[int32]]:
            let result: Result[int32, list[int32]] = parse_value()
            let value: int32 = try result
            return Ok(value)
        """
    )

    assert 'call void @"sigil_list_retain"' in ir_text
    binding.parse_assembly(ir_text).verify()


def test_try_releases_owned_argument_before_propagating_error() -> None:
    ir_text = generate(
        """
        fn parse_value() -> Result[int32, string]:
            return Err('bad')

        fn consume(values: list[int32], value: int32) -> Result[int32, string]:
            return Ok(value)

        fn compute() -> Result[int32, string]:
            return consume([1], try parse_value())
        """
    )

    try_error = ir_text.split("try_error:", 1)[1].split("try_merge:", 1)[0]
    assert 'call void @"sigil_list_release"' in try_error


def test_try_coerces_assignable_success_and_error_types() -> None:
    ir_text = generate(
        """
        fn parse_value() -> Result[int32, int32]:
            return Err(7)

        fn compute() -> Result[int64, int64]:
            let value: int64 = try parse_value()
            return Ok(value)
        """
    )

    assert "sext" in ir_text
    binding.parse_assembly(ir_text).verify()


def test_try_retains_borrowed_result_success_before_local_cleanup() -> None:
    ir_text = generate(
        """
        fn parse_value() -> Result[list[int32], string]:
            return Ok([1])

        fn compute() -> Result[list[int32], string]:
            let result: Result[list[int32], string] = parse_value()
            let value: list[int32] = try result
            return Ok(value)
        """
    )

    assert 'call void @"sigil_list_retain"' in ir_text
    binding.parse_assembly(ir_text).verify()


def test_result_constructor_retains_borrowed_managed_payload() -> None:
    ir_text = generate(
        """
        fn make() -> Result[list[int32], string]:
            let values: list[int32] = [1]
            return Ok(values)
        """
    )

    assert 'call void @"sigil_list_retain"' in ir_text
    binding.parse_assembly(ir_text).verify()


def test_codegen_coerces_assignable_result_return_type() -> None:
    ir_text = generate(
        """
        fn source() -> Result[int32, int32]:
            return Ok(1)

        fn target() -> Result[int64, int64]:
            return source()
        """
    )

    # The value and the error are widened.
    assert ir_text.count("sext i32") == 2
    binding.parse_assembly(ir_text).verify()


def test_codegen_stores_result_in_record_field() -> None:
    ir_text = generate(
        """
        record Box:
            value: Result[int32, string]

        fn main() -> None:
            let box: Box = Box { value: Ok(1) }
        """
    )

    assert "{i8, i32, i8*}" in ir_text
    binding.parse_assembly(ir_text).verify()


def test_codegen_contextualizes_result_record_default() -> None:
    ir_text = generate(
        """
        record Box:
            value: Result[int32, string] = Ok(1)

        fn main() -> None:
            let box: Box = Box {}
        """
    )

    binding.parse_assembly(ir_text).verify()


@pytest.mark.parametrize("constructor", ["Ok([1])", "Err([1])"])
def test_codegen_copies_managed_result_record_field(constructor: str) -> None:
    error_type = "string" if constructor.startswith("Ok") else "list[int32]"
    success_type = "list[int32]"
    ir_text = generate(
        f"""
        record Box:
            value: Result[{success_type}, {error_type}]

        fn main() -> None:
            let box: Box = Box {{ value: {constructor} }}
            let copy: Box = box
        """
    )

    assert "record_result_copy" in ir_text
    binding.parse_assembly(ir_text).verify()


def test_codegen_specializes_generic_record_with_result_field() -> None:
    ir_text = generate(
        """
        record Box[T]:
            value: T

        fn main() -> None:
            let box: Box[Result[int32, string]] = Box { value: Ok(1) }
        """
    )

    assert "{i8, i32, i8*}" in ir_text
    binding.parse_assembly(ir_text).verify()
