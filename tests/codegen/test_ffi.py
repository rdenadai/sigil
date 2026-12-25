"""LLVM IR of C imports, variadic calls, C pointers, and C exports.

Coverage program: docs/examples/04-expert/28-c-ffi.sl
"""

import re
from pathlib import Path
from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.types import CFunctionPointerType
from src.analyzer.c_symbols import COMPILER_C_FUNCTIONS
from src.codegen import CodeGenerator
from src.codegen.base import CodegenError
from src.lexer import Lexer
from src.parser import ASTType, Parser
from conftest import find_first


def _generate(source: str, **options: object) -> str:
    tokens = Lexer("ffi.sl", dedent(source).splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    return CodeGenerator(analysis, **options).generate()  # type: ignore[arg-type]


def test_import_wrapper_converts_string_arguments() -> None:
    ir_text = _generate(
        """
        extern 'C' fn strlen(text: string) -> int64

        fn main() -> int32:
            unsafe:
                print(strlen('abc'))
            return 0
        """
    )
    assert 'declare i64 @"strlen"(i8* %".1")' in ir_text
    wrapper = ir_text[ir_text.index('define linkonce_odr i64 @"sigil__strlen"') :]
    wrapper = wrapper[: wrapper.index("}")]
    assert 'call i8* @"sigil_ffi_cstring"' in wrapper
    assert 'call i64 @"strlen"(i8* %"c_string_argument")' in wrapper
    assert 'call void @"free"(i8* %"c_string_argument")' in wrapper


def test_unused_import_has_no_wrapper() -> None:
    ir_text = _generate("extern 'C' fn missing_c_function() -> int32\n\nfn main() -> int32:\n    return 0\n")
    assert "missing_c_function" not in ir_text


def test_small_integers_carry_their_c_extension() -> None:
    ir_text = _generate(
        """
        extern 'C' fn widen(small: int8, unsigned: byte, flag: bool) -> int8

        fn main() -> int32:
            unsafe:
                print(widen(int8(1), byte(2), true))
            return 0
        """
    )
    assert 'declare signext i8 @"widen"(i8 signext %".1", i8 zeroext %".2", i1 zeroext %".3")' in ir_text


def test_variadic_call_passes_promoted_extra_arguments() -> None:
    ir_text = _generate(
        """
        extern 'C' fn printf(format: string, ...) -> int32

        fn main() -> int32:
            unsafe:
                printf('%d %ld %f %s', 1, int64(2), 1.5, 'x')
            return 0
        """
    )
    assert 'declare i32 @"printf"(i8* %".1", ...)' in ir_text
    call = re.search(r'call i32 \(i8\*, \.\.\.\) @"printf"\((.*)\)', ir_text)
    assert call is not None
    assert [argument.split()[0] for argument in call.group(1).split(", ")] == ["i8*", "i32", "i64", "double", "i8*"]
    assert ir_text.count('call i8* @"sigil_ffi_cstring"') == 2
    assert 'define linkonce_odr i32 @"sigil__printf"' not in ir_text


def test_pointer_null_check_and_cstring_conversion() -> None:
    ir_text = _generate(
        """
        extern 'C' fn getenv(name: cstring) -> cstring
        extern 'C' fn env_name() -> cstring

        fn main() -> int32:
            unsafe:
                let value = getenv(env_name())
            if not value.is_null():
                print(string(value))
            return 0
        """
    )
    assert re.search(r'icmp eq i8\* %"[^"]+", null', ir_text)
    assert 'call i8* @"sigil_ffi_string"' in ir_text


def test_export_wraps_the_sigil_function_and_runs_initializers_once() -> None:
    ir_text = _generate(
        """
        let offset: int32 = 1

        extern 'C' fn add(left: int32, right: int32) -> int32:
            return left + right + offset

        fn main() -> int32:
            return add(1, 2)
        """,
        module_name="lib",
        module_initializers=("lib",),
        ffi_init=True,
    )
    export = ir_text[ir_text.index('define i32 @"add"(i32 %".1", i32 %".2")') :]
    export = export[: export.index("}")]
    assert 'call void @"sigil.ffi.init"()' in export
    assert re.search(r'call i32 @"sigil__add"\(i8\* null, i32 %"\.1", i32 %"\.2"\)', export)
    init = ir_text[ir_text.index('define void @"sigil.ffi.init"()') :]
    assert 'call void @".sigil.module.init.sigil_module_3_lib_"()' in init[: init.index("}")]
    main = ir_text[ir_text.index('define i32 @"main"()') :]
    assert 'call void @"sigil.ffi.init"()' in main[: main.index("}")]
    assert '@"sigil.ffi.init.done" = internal global i1 0' in ir_text


def test_import_of_a_compiler_c_function_shares_its_declaration() -> None:
    ir_text = _generate(
        """
        extern 'C' fn putchar(c: int32) -> int32

        fn main() -> int32:
            unsafe:
                putchar(65)
            print((1, 2))
            return 0
        """
    )
    assert ir_text.count('declare i32 @"putchar"(i32') == 1


def test_codegen_declares_c_library_functions_only_from_the_table() -> None:
    # Any other C function that codegen declared by name could disagree with an extern of the same name.
    codegen = Path(__file__).parents[2] / "src/codegen"
    names = {
        name
        for path in codegen.rglob("*.py")
        for name in re.findall(r'globals\.get\("([^"{]+)"\)', path.read_text())
        if not name.startswith(("sigil", "llvm."))
    }
    assert names == set()
    assert set(
        re.findall(
            r'compiler_c_function\(self\.module, "(\w+)"\)', "".join(path.read_text() for path in codegen.rglob("*.py"))
        )
    ) <= set(COMPILER_C_FUNCTIONS)


@pytest.mark.parametrize("name", sorted(COMPILER_C_FUNCTIONS))
def test_compiler_c_functions_have_llvm_signatures(name: str) -> None:
    from llvmlite import ir

    from src.codegen.ffi import compiler_c_function

    module = ir.Module()
    assert compiler_c_function(module, name) is compiler_c_function(module, name)


def _generate_program(tmp_path: Path, library: str, entry: str) -> str:
    from src.module_compiler import analyze_module_graph, compile_module_graph
    from src.module_graph import load_module_graph

    (tmp_path / "clib.sl").write_text("module clib\n" + library)
    path = tmp_path / "main.sl"
    path.write_text(entry)
    graph = load_module_graph(path, Parser(Lexer("main.sl", entry.splitlines()).tokenize()).parse())
    return compile_module_graph(graph, analyze_module_graph(graph))


def test_variadic_call_through_a_module_member(tmp_path: Path) -> None:
    ir_text = _generate_program(
        tmp_path,
        "export extern 'C' fn printf(format: string, ...) -> int32\n",
        "import clib\n\nfn main() -> int32:\n    unsafe:\n        clib.printf('%d %f\\n', 1, 2.5)\n    return 0\n",
    )
    assert re.search(r'call i32 \(ptr, \.\.\.\) @"?printf"?\(ptr %"?[\w.]+"?, i32 1, double 2\.5', ir_text)
    assert "sigil_ffi_cstring" in ir_text


def test_export_in_a_non_root_module_runs_every_initializer(tmp_path: Path) -> None:
    ir_text = _generate_program(
        tmp_path,
        "let base: int32 = 10\n\nextern 'C' fn shift(value: int32) -> int32:\n    return value + base\n",
        "import clib\n\nlet unused: int32 = 1\n\nfn main() -> int32:\n    return 0\n",
    )
    export = ir_text[re.search(r'define i32 @"?shift"?\(', ir_text).start() :]
    export = export[: export.index("}")]
    assert re.search(r'call void @"?sigil\.ffi\.init"?\(\)', export)
    assert re.search(r'call i32 @"?sigil_module_\w*clib\w*shift"?\(ptr null', export)
    init = ir_text[re.search(r'define void @"?sigil\.ffi\.init"?\(\)', ir_text).start() :]
    init = init[: init.index("}")]
    assert init.count(".sigil.module.init.") == 2


def test_callback_passes_a_c_entry_point_without_environment() -> None:
    ir_text = _generate(
        """
        extern 'C' fn each(count: int32, visit: cfn[int32, bool, None]) -> None

        fn visit(index: int32, flag: bool) -> None:
            print(index)

        fn main() -> int32:
            unsafe:
                each(2, visit)
                each(2, visit)
                each(1, lambda index, flag => print(flag))
            return 0
        """
    )
    assert ir_text.count('define internal void @"sigil__visit.c_callback"(i32 %".1", i1 zeroext %".2")') == 1
    entry = ir_text[ir_text.index('@"sigil__visit.c_callback"(i32') :]
    assert 'call void @"sigil__visit"(i8* null, i32 %".1", i1 %".2")' in entry[: entry.index("}")]
    assert re.search(r'define internal void @"[^"]*lambda[^"]*\.c_callback"', ir_text)
    assert 'declare void @"each"(i32 %".1", i8* %".2")' in ir_text


def test_repr_c_record_lays_out_fields_in_order() -> None:
    ir_text = _generate(
        """
        @repr(C)
        record Inner:
            flag: bool
            small: int8

        @repr(C)
        record Point:
            x: int32
            y: float64
            inner: Inner
            name: cstring
            next: ptr[Point]

        extern 'C' fn first(point: ptr[Point]) -> ptr[Point]:
            return point
        """
    )
    assert '%"sigil.record.Inner" = type {i1, i8}' in ir_text
    assert '%"sigil.record.Point" = type {i32, double, %"sigil.record.Inner", i8*, i8*}' in ir_text


def test_unsafe_pointer_access_loads_stores_and_moves_by_element() -> None:
    ir_text = _generate(
        """
        extern 'C' fn malloc(size: int64) -> ptr[byte]

        fn main() -> int32:
            unsafe:
                let numbers = ptr[float64](malloc(32))
            unsafe:
                numbers.offset(2).write(1.5)
                print(numbers.read())
            print(ptr[int32]().is_null())
            return 0
        """
    )
    assert re.search(r'getelementptr double, double\* %"c_address(\.\d+)?", i64 2', ir_text)
    assert re.search(r'store double 0x3ff8000000000000, double\* %"c_address', ir_text)
    assert re.search(r'load double, double\* %"c_address', ir_text)
    assert 'store i8* null, i8** %"scalar_temporary_receiver"' in ir_text


def test_callback_lambda_with_captures_is_a_codegen_error() -> None:
    # The analyzer rejects such a lambda (E0350); codegen refuses it too rather than pass a null environment.
    source = dedent(
        """
        extern 'C' fn each(count: int32, visit: cfn[int32, None]) -> None

        fn run(offset: int32) -> None:
            let show = lambda index: int32 -> None => print(index + offset)
            show(1)
        """
    )
    analysis = SemanticAnalyzer(Parser(Lexer("ffi.sl", source.splitlines()).tokenize()).parse()).analyze()
    callback = find_first({"body": analysis["body"]}, ASTType.LAMBDA_EXPRESSION)
    callback.metadata["c_callback"] = (CFunctionPointerType(analysis["node_types"][id(callback)]), None)
    with pytest.raises(CodegenError, match="cannot capture"):
        CodeGenerator(analysis).generate()


def test_a_large_struct_in_a_repr_c_record_stays_inline() -> None:
    # docs/examples/04-expert/28-c-ffi.sl: C reads the fields at their offsets, so none can be a pointer to a cell.
    fields = "".join(f"    f{index}: int32\n" for index in range(20))
    values = ", ".join(f"f{index}: {index}" for index in range(20))
    ir_text = _generate(f"""@repr(C)
record Inner:
{fields}
@repr(C)
record Outer:
    inner: Inner
    last: int32
fn main() -> None:
    let outer = Outer {{ inner: Inner {{ {values} }}, last: 1 }}
    print(outer.inner.f3)
""")
    assert '%"sigil.record.Outer" = type {%"sigil.record.Inner", i32}' in ir_text
