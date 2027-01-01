import re
from pathlib import Path
from textwrap import dedent

import pytest
from llvmlite import binding

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.codegen.codegen import CodegenError
from src.lexer import Lexer
from src.module_compiler import analyze_module_graph, compile_module_graph
from src.module_graph import load_module_graph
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


def test_codegen_lowers_std_math_calls_and_callable_entry_point(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/12b-standard-math.sl: direct calls use the intrinsic.
    source = tmp_path / "main.sl"
    source.write_text("""import std.numbers.math as math
from std.numbers.math import sqrt as root

fn main() -> None:
    print(math.sqrt(x=16))
    print(root(25))
    let callback = root
    print(callback(36))
""")
    ast = Parser(Lexer(source.name, source.read_text().splitlines()).tokenize()).parse()
    graph = load_module_graph(source, ast)
    llvm_module = binding.parse_assembly(compile_module_graph(graph, analyze_module_graph(graph)))
    llvm_module.verify()
    main = str(llvm_module.get_function("main"))
    wrapper = str(llvm_module.get_function("sigil_module_3_std_7_numbers_4_math___sqrt"))
    assert main.count("call double @llvm.sqrt.f64") == 2
    assert "@sigil_module_3_std_7_numbers_4_math___sqrt" in main
    assert wrapper.count("call double @llvm.sqrt.f64") == 1


def _compile_graph(source: Path) -> str:
    ast = Parser(Lexer(source.name, source.read_text().splitlines()).tokenize()).parse()
    graph = load_module_graph(source, ast)
    return compile_module_graph(graph, analyze_module_graph(graph))


def test_codegen_lowers_std_math_c_symbols_without_exposing_them(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/12b-standard-math.sl: a C symbol is only a lowering.
    source = tmp_path / "main.sl"
    source.write_text("""import std.numbers.math as math

fn atan2(value: int32) -> int32:
    return value

fn main() -> None:
    print(math.atan2(x=1, y=0))
    let angle: Callable[float64, float64, float64] = math.atan2
    print(angle(0, 1))
    print(atan2(1))
""")
    llvm_module = binding.parse_assembly(_compile_graph(source))
    llvm_module.verify()
    main = str(llvm_module.get_function("main"))
    wrapper = str(llvm_module.get_function("sigil_module_3_std_7_numbers_4_math___atan2"))
    assert main.count("call double @atan2(") == 1
    assert wrapper.count("call double @atan2(") == 1
    assert llvm_module.get_function("atan2").is_declaration


def test_codegen_without_std_imports_emits_no_native_functions(tmp_path: Path) -> None:
    # docs/examples/02-intermediate/12b-standard-math.sl: only programs that import std.numbers.math pay for it.
    source = tmp_path / "main.sl"
    source.write_text("fn sin(x: float64) -> float64:\n    return x\n\nfn main() -> None:\n    print(sin(1.0))\n")
    ir_text = _compile_graph(source)
    assert "std" not in ir_text
    assert "define double @sigil__sin(" in ir_text
    assert "@sin(" not in ir_text


@pytest.mark.parametrize(("kind", "instruction"), [("byte", "zext"), ("int8", "sext")])
@pytest.mark.parametrize("nested", [False, True])
def test_codegen_widens_main_status_to_i32(kind: str, instruction: str, nested: bool) -> None:
    body = "    if true:\n        return status\n    return 0" if nested else "    return status"
    ir_text = CodeGenerator(analyze(f"fn main() -> int32:\n    let status = {kind}(5)\n{body}\n")).generate()
    binding.parse_assembly(ir_text).verify()
    assert re.search(rf"\b{instruction} i8 .* to i32", ir_text)


@pytest.mark.parametrize(
    "source",
    ["[1, 2]", "![1, 2]", "'é'"],
    ids=["list", "array", "string"],
)
def test_codegen_lowers_main_result_return_inside_for(source: str) -> None:
    ir_text = CodeGenerator(
        analyze(
            f"""
            fn main() -> Result[None, PipelineError]:
                for value in {source}:
                    return Ok(None)
                return Ok(None)
            """
        )
    ).generate()
    binding.parse_assembly(ir_text).verify()


@pytest.mark.parametrize(
    ("source", "iterable"),
    [
        ("[1, 2]", "iter(values)"),
        ("[1, 2]", "values"),
        ("![1, 2]", "values"),
        ("'é'", "values"),
    ],
    ids=["iterator", "list", "array", "string"],
)
def test_codegen_reuses_fixed_stack_slots_in_nested_for(source: str, iterable: str) -> None:
    ir_text = CodeGenerator(
        analyze(
            f"""
            fn main() -> Result[None, PipelineError]:
                let values = {source}
                for outer in 0..2:
                    for index, value in {iterable}:
                        let doubled = index + index
                        print(doubled)
                return Ok(None)
            """
        )
    ).generate()
    llvm = binding.parse_assembly(ir_text)
    llvm.verify()
    alloca_blocks = {
        block.name
        for block in llvm.get_function("main").blocks
        for instruction in block.instructions
        if instruction.opcode == "alloca"
    }
    assert alloca_blocks == {"entry"}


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


@pytest.mark.parametrize(
    "body",
    [
        "        loop:\n            break\n",
        "        for value in 0..1:\n            break\n",
        "        if false:\n            break\n",
        "        if flag:\n            continue\n        else:\n            return 1\n        break\n",
    ],
    ids=["inner-loop", "inner-for", "constant-false", "unreachable"],
)
def test_codegen_accepts_unconditional_loop_without_reachable_outer_break(body: str) -> None:
    source = f"fn choose(flag: bool) -> int32:\n    loop:\n{body}        return 1\n"
    ir_text = CodeGenerator(analyze(source)).generate()
    binding.parse_assembly(ir_text).verify()
    assert re.search(r"(?m)^loop_exit:\n  unreachable$", ir_text)


def test_codegen_accepts_return_after_unconditional_loop_break() -> None:
    ir_text = CodeGenerator(
        analyze(
            """
            fn choose(flag: bool) -> int32:
                loop:
                    if flag:
                        break
                    else:
                        return 1
                return 2
            """
        )
    ).generate()
    binding.parse_assembly(ir_text).verify()


def test_numeric_separators_compile_to_verified_llvm() -> None:
    ir_text = CodeGenerator(
        analyze(
            """
            fn main() -> None:
                let decimal: int32 = 1_000
                let binary: int32 = 0b1010_0101
                let hexadecimal: int32 = 0xFF_FF
                let ratio: float64 = 1_000.25e1_0
            """
        )
    ).generate()

    binding.parse_assembly(ir_text).verify()
    assert "store i32 1000" in ir_text
    assert "store i32 165" in ir_text
    assert "store i32 65535" in ir_text
    assert "store double 0x42a231c6eb320000" in ir_text


def test_codegen_emits_unit_result_and_tuple_iterator_symbols() -> None:
    analysis = analyze(
        """
        fn consume() -> Result[None, string]:
            let values: tuple[int32, ...] = (1, 2, 3)
            let cursor = iter(values)
            let value = next(cursor)
            return Ok(None)
        """
    )

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert "sigil_tuple_iterator_new" in ir_text
    assert "sigil_iterator_next" in ir_text


def test_codegen_releases_iterator_on_normal_exit_after_try_loop() -> None:
    analysis = analyze(
        """
        fn main() -> Result[None, PipelineError]:
            let values: list[int32] = [1, 2]
            try:
                for value in iter(values):
                    print(value)
            catch Err(error):
                print('error')
            return Ok(None)
        """
    )

    ir_text = CodeGenerator(analysis).generate()
    binding.parse_assembly(ir_text).verify()

    exit_block = re.search(r"(?m)^iterator_exit:\n((?:[ \t].*\n|\n)*)", ir_text)
    assert exit_block is not None
    assert 'call void @"sigil_iterator_release"' in exit_block.group(1)


def test_codegen_rejects_missing_node_type() -> None:
    analysis = analyze("let value: int32 = 1")
    analysis["node_types"].clear()

    with pytest.raises(CodegenError, match="Missing semantic type"):
        CodeGenerator(analysis).generate()


def test_codegen_lowers_protocol_parameter_and_witness_dispatch() -> None:
    analysis = analyze(
        """
        protocol Sized:
            length: int32

        class Box:
            length: int32 = 41

        fn read(value: Sized) -> int32:
            return value.length

        fn converted(value: Box) -> Sized:
            return value
        """
    )

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert "sigil.protocol.Sized" in ir_text
    assert "sigil.witness.Sized.Box" in ir_text
    assert 'define i32 @"sigil__read"' in ir_text
    assert "protocol_field_read" in ir_text


def test_codegen_lowers_parameterized_protocol_value_with_witness_dispatch() -> None:
    analysis = analyze(
        """
        protocol Container[T]:
            value: T
            fn get(self) -> T:
                ...

        class Box:
            value: int32 = 41

            fn get(self) -> int32:
                return self.value

        fn read(value: Container[int32]) -> int32:
            return value.get() + value.value

        fn main() -> int32:
            return read(Box())
        """
    )

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert "sigil.witness.Container.Box" in ir_text
    assert "protocol_method" in ir_text
    assert "protocol_field_read" in ir_text


def test_codegen_boxes_concrete_return_as_protocol_value() -> None:
    analysis = analyze(
        """
        protocol Sized:
            fn value(self) -> int32:
                ...

        class Box:
            fn value(self) -> int32:
                return 41

        fn make() -> Sized:
            return Box()
        """
    )

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()


def test_codegen_lowers_associated_option_return_without_reboxing() -> None:
    analysis = analyze(
        """
        protocol Producer:
            type Item
            fn get(self) -> Option[Item]:
                ...

        class Box:
            fn get(self) -> Option[int32]:
                return 41

        fn converted(value: Box) -> Producer[Item=int32]:
            return value
        """
    )

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()


def test_codegen_lowers_compound_protocol_field_assignment() -> None:
    analysis = analyze(
        """
        protocol Counter:
            value: int32

        class Box:
            value: int32 = 1

        fn increment(counter: Counter) -> int32:
            counter.value += 1
            return counter.value

        fn converted(value: Box) -> Counter:
            return value
        """
    )

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()


def test_codegen_preserves_associated_protocol_binding_in_witness_signature() -> None:
    analysis = analyze(
        """
        protocol Producer:
            type Item
            fn get(self) -> Item:
                ...

        class Box:
            fn get(self) -> int32:
                return 42

        fn read(value: Producer[Item=int32]) -> int32:
            return value.get()

        fn main() -> int32:
            return read(Box())
        """
    )

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert "sigil.witness.Producer.Box" in ir_text
    assert 'define i32 @"sigil.protocol.Producer.Box.get"' in ir_text


def test_codegen_lowers_protocol_field_assignment() -> None:
    analysis = analyze(
        """
        protocol Sized:
            length: int32

        class Box:
            length: int32 = 1

        fn update(value: Sized) -> int32:
            value.length := 42
            return value.length

        fn converted(value: Box) -> Sized:
            return value
        """
    )

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert "sigil.protocol.Sized.Box.length.write" in ir_text


def test_codegen_checks_protocol_self_arguments_at_erased_boundary() -> None:
    analysis = analyze(
        """
        protocol Comparable:
            fn compare(self, other: Self) -> int32:
                ...

        class Number:
            fn compare(self, other: Self) -> int32:
                return 0

        fn converted(value: Number) -> Comparable:
            return value
        """
    )

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert "self_mismatch" in ir_text


def test_codegen_reboxes_protocol_self_return() -> None:
    analysis = analyze(
        """
        protocol Cloneable:
            fn clone(self) -> Self:
                ...

        class Box:
            value: int32 = 42

            fn clone(self) -> Box:
                return self

        fn converted(value: Box) -> Cloneable:
            return value
        """
    )

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert "sigil.protocol.Cloneable.Box.clone" in ir_text


def test_codegen_lowers_protocol_option_self_return() -> None:
    analysis = analyze(
        """
        protocol Cloneable:
            fn clone(self) -> Option[Self]:
                ...

        class Box:
            fn clone(self) -> Option[Box]:
                return self

        fn read(value: Cloneable) -> Option[Cloneable]:
            return value.clone()

        fn converted(value: Box) -> Cloneable:
            return value
        """
    )

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()


def test_codegen_lowers_protocol_bound_generic_receiver() -> None:
    analysis = analyze(
        """
        protocol Producer:
            type Item
            fn get(self) -> Item:
                ...

        class Box:
            fn get(self) -> int32:
                return 41

        fn read[T: Producer[Item=int32]](value: T) -> int32:
            return value.get()

        fn main() -> int32:
            return read(Box())
        """
    )

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()


def test_codegen_selects_unique_witness_for_bare_associated_protocol() -> None:
    analysis = analyze(
        """
        protocol Producer:
            type Item
            fn get(self) -> Item:
                ...

        class Box:
            fn get(self) -> int32:
                return 41

        fn consume(value: Producer) -> int32:
            return 0

        fn main() -> int32:
            return consume(Box())
        """
    )

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()


def test_codegen_passes_protocol_data_and_witness_for_option_ownership() -> None:
    analysis = analyze(
        """
        protocol Sized:
            length: int32

        class Box:
            length: int32 = 42

        fn keep(value: Option[Sized]) -> int32:
            let copy: Option[Sized] = value
            return 0

        fn converted(value: Box) -> Sized:
            return value
        """
    )

    ir_text = CodeGenerator(analysis).generate()

    binding.parse_assembly(ir_text).verify()
    assert re.search(r'call void @"sigil_protocol_retain"\(i8\* [^,]+, i8\*', ir_text)
    assert re.search(r'call void @"sigil_protocol_release"\(i8\* [^,]+, i8\*', ir_text)


def test_codegen_rejects_unknown_semantic_type() -> None:
    analysis = analyze("let value = None")

    with pytest.raises(CodegenError, match="Unknown semantic type"):
        CodeGenerator(analysis).generate()


def test_codegen_lowers_int32_assignment_and_floor_division() -> None:
    source = """
        fn main() -> None:
            let value: int32 = 8
            value := (value // 2) + (value % 8)
    """
    ir_text = CodeGenerator(analyze(source)).generate()
    assert re.search(r"ashr i32 .*, 1$", ir_text, re.MULTILINE)
    assert re.search(r"and i32 .*, 7$", ir_text, re.MULTILINE)
    assert "sdiv i32" not in ir_text and "srem i32" not in ir_text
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
                let summed: float32 = float32(1.0) + float32(2.0)
                let diffed: float32 = float32(3.0) - float32(0.5)
                let scaled: float32 = float32(3.14) * float32(2.0)
            """
        )
    ).generate()

    binding.parse_assembly(ir_text).verify()
    assert "fdiv float" in ir_text
    assert ir_text.count("fadd float") >= 1
    assert ir_text.count("fsub float") >= 1
    assert ir_text.count("fmul float") >= 1


def test_codegen_lowers_float64_addition_subtraction_multiplication() -> None:
    ir_text = CodeGenerator(
        analyze(
            """
            class Circle:
                radius: float64 = 1.0

                fn area(self) -> float64:
                    return float64(3.14) * self.radius * self.radius

            fn main() -> None:
                let s: float64 = float64(1.0) + float64(2.0) - float64(0.5)
            """
        )
    ).generate()

    binding.parse_assembly(ir_text).verify()
    assert ir_text.count("fadd double") >= 1
    assert ir_text.count("fsub double") >= 1
    area_match = re.search(r'@("|\.?)Circle\.area"\([^)]*\)\s*\{([^}]*)\}', ir_text, re.DOTALL)
    assert area_match is not None, "Circle.area not found in IR"
    area_body = area_match.group(2)
    assert area_body.count("fmul double") == 2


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

    assert 'define i32 @"sigil__add"(i8* %".1", i32 %".2", i32 %".3")' in ir_text
    assert 'call i32 @"sigil__add"(i8* null, i32 1, i32 2)' in ir_text


def test_codegen_lowers_variadic_tuple_to_verified_runtime_handle() -> None:
    ir_text = CodeGenerator(
        analyze(
            """
            fn main() -> None:
                let values: tuple[int32, ...] = (1, 2, 3)
            """
        )
    ).generate()

    binding.parse_assembly(ir_text).verify()
    assert 'call i8* @"sigil_tuple_new"' in ir_text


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

    assert 'define i32 @"sigil__update"(i8* %".1")' in ir_text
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

    assert 'define i32 @"sigil__choose"(i8* %".1", i1 %".2")' in ir_text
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
    assert ir_text.count('define i32 @"sigil__choose"') == 1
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
