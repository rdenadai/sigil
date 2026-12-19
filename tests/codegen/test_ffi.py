"""LLVM IR of C imports, variadic calls, C pointers, and C exports.

Coverage program: docs/examples/04-expert/28-c-ffi.sl
"""

import re
from pathlib import Path
from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.c_symbols import COMPILER_C_FUNCTIONS
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def _generate(source: str, **options: object) -> str:
    tokens = Lexer("ffi.sl", dedent(source).splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    return CodeGenerator(analysis, **options).generate()  # type: ignore[arg-type]


def test_import_wrapper_converts_string_arguments() -> None:
    ir_text = _generate(
        """
        extern 'C' fn strlen(text: string) -> int64

        fn main() -> int32:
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
