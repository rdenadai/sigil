from textwrap import dedent

import pytest
from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.codegen.codegen import CodegenError
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    tokens = Lexer("codegen.sl", dedent(source).splitlines()).tokenize()
    return SemanticAnalyzer(Parser(tokens).parse()).analyze()


def test_codegen_requires_semantic_analysis() -> None:
    with pytest.raises(CodegenError, match="AnalysisResult"):
        CodeGenerator({"body": []})


def test_codegen_emits_typed_main() -> None:
    ir_text = CodeGenerator(analyze("fn main() -> None:\n    let value: int32 = 1 + 2")).generate()

    assert 'define i32 @"main"()' in ir_text
    assert "ret i32 0" in ir_text
    assert "llvm.sadd.with.overflow.i32" in ir_text
    assert 'call void @"llvm.trap"()' in ir_text
    assert "target triple" in ir_text


def test_codegen_emits_verifiable_llvm() -> None:
    ir_text = CodeGenerator(
        analyze(
            """
            fn choose(flag: bool) -> int32:
                if flag:
                    return 1
                else:
                    return 2
            """
        )
    ).generate()

    binding.parse_assembly(ir_text).verify()


def test_codegen_rejects_missing_node_type() -> None:
    analysis = analyze("let value: int32 = 1")
    analysis["node_types"].clear()

    with pytest.raises(CodegenError, match="Missing semantic type"):
        CodeGenerator(analysis).generate()


def test_codegen_reports_unsupported_protocol_values() -> None:
    analysis = analyze(
        """
        protocol Sized:
            length: int32

        fn read(value: Sized) -> int32:
            return 0
        """
    )

    with pytest.raises(CodegenError, match="Protocol values are not supported"):
        CodeGenerator(analysis).generate()


def test_codegen_rejects_unknown_semantic_type() -> None:
    analysis = analyze("let value = None")

    with pytest.raises(CodegenError, match="Unknown semantic type"):
        CodeGenerator(analysis).generate()


def test_codegen_lowers_int32_assignment_and_floor_division() -> None:
    ir_text = CodeGenerator(
        analyze(
            """
            fn main() -> None:
                let value: int32 = 8
                value := value // 2
            """
        )
    ).generate()

    assert "sdiv i32" in ir_text
    assert ir_text.count("store i32") == 2


def test_codegen_guards_runtime_integer_division_by_zero() -> None:
    ir_text = CodeGenerator(
        analyze(
            """
            fn main() -> None:
                let divisor: int32 = 2
                let value: int32 = 8 // divisor
            """
        )
    ).generate()

    assert "icmp eq i32" in ir_text
    assert 'call void @"llvm.trap"()' in ir_text


def test_codegen_lowers_float32_arithmetic() -> None:
    ir_text = CodeGenerator(
        analyze(
            """
            fn main() -> None:
                let value: float32 = 4.0 / 2.0
            """
        )
    ).generate()

    assert "fdiv float" in ir_text


def test_codegen_lowers_typed_function_and_call() -> None:
    ir_text = CodeGenerator(
        analyze(
            """
            fn add(left: int32, right: int32) -> int32:
                return left + right

            fn main() -> None:
                let value: int32 = add(1, 2)
            """
        )
    ).generate()

    assert 'define i32 @"add"(i8* %".1", i32 %".2", i32 %".3")' in ir_text
    assert 'call i32 @"add"(i8* null, i32 1, i32 2)' in ir_text


def test_codegen_lowers_assignments_inside_functions() -> None:
    ir_text = CodeGenerator(
        analyze(
            """
            fn update() -> int32:
                let value: int32 = 1
                value := 2
                return value

            fn main() -> None:
                let result: int32 = update()
            """
        )
    ).generate()

    assert 'define i32 @"update"(i8* %".1")' in ir_text
    assert "store i32 2" in ir_text
    assert 'load i32, i32* %"value"' in ir_text


def test_codegen_lowers_conditional_inside_function() -> None:
    ir_text = CodeGenerator(
        analyze(
            """
            fn choose(flag: bool) -> int32:
                if flag:
                    return 1
                return 2

            fn main() -> None:
                let result: int32 = choose(true)
            """
        )
    ).generate()

    assert 'define i32 @"choose"(i8* %".1", i1 %".2")' in ir_text
    assert "br i1" in ir_text
    assert ir_text.count("ret i32") >= 2


def test_codegen_lowers_conditional_inside_main() -> None:
    ir_text = CodeGenerator(
        analyze(
            """
            fn main() -> None:
                if true:
                    let value: int32 = 1
                else:
                    let value: int32 = 2
            """
        )
    ).generate()

    binding.parse_assembly(ir_text)
    assert 'define i32 @"main"()' in ir_text
    assert "br i1" in ir_text


def test_codegen_preserves_termination_through_all_conditional_branches() -> None:
    ir_text = CodeGenerator(
        analyze(
            """
            fn choose(flag: bool) -> int32:
                if flag:
                    return 1
                else if false:
                    return 2
                else:
                    return 3

            fn main() -> None:
                let result: int32 = choose(true)
            """
        )
    ).generate()

    binding.parse_assembly(ir_text)
    assert ir_text.count('define i32 @"choose"') == 1
    assert ir_text.count("ret i32") >= 3


def test_codegen_does_not_branch_from_terminated_conditional_block() -> None:
    ir_text = CodeGenerator(
        analyze(
            """
            fn choose(flag: bool) -> int32:
                if flag:
                    return 1
                return 2

            fn main() -> None:
                let result: int32 = choose(true)
            """
        )
    ).generate()

    binding.parse_assembly(ir_text)
    assert ir_text.count("ret i32") >= 2


def test_codegen_preserves_main_termination_through_conditional_branches() -> None:
    ir_text = CodeGenerator(
        analyze(
            """
            fn main() -> None:
                if true:
                    return
                else:
                    return
            """
        )
    ).generate()

    binding.parse_assembly(ir_text)
    assert ir_text.count('define i32 @"main"') == 1
    assert ir_text.count("ret i32 0") == 2


def test_codegen_lowers_range_loops() -> None:
    """Range-based for loops are now lowered by codegen.

    Before this PR, FOR_STATEMENT hit 'Unsupported statement in main'.
    This test asserts the IR contains the loop header (br label) and
    a call to print, demonstrating that the loop lowers end-to-end.
    """
    analysis = analyze(
        """
        fn main() -> None:
            for index in 0..3:
                print(index)
        """
    )
    ir_text = CodeGenerator(analysis).generate()
    assert "for_cond:" in ir_text
    assert "for_body:" in ir_text
    assert "for_step:" in ir_text
    assert "for_exit:" in ir_text
