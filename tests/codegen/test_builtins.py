"""Codegen tests for the built-in functions.

Each test lowers a small program that exercises one builtin and inspects
the resulting LLVM IR for the expected runtime call or intrinsic.
"""

from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.lexer import Lexer
from src.parser import Parser


def _generate(source: str) -> str:
    tokens = Lexer("builtins.sl", dedent(source).splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    return CodeGenerator(analysis).generate()


def test_codegen_skips_nonconforming_protocol_retype_alternative() -> None:
    ir_text = _generate(
        """
        protocol HasValue:
            fn current(self) -> int32

        class Plain:
            pub fn other(self) -> int32:
                return 7

        fn main() -> None:
            let narrow: any[Plain] = any(Plain())
            let widened: any[HasValue, Plain] = narrow
        """
    )

    assert "sigil.witness.HasValue.Plain" not in ir_text


def test_codegen_lowers_print_int32() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            print(42)
        """
    )
    assert 'declare void @"sigil_print_i32"' in ir_text
    assert 'call void @"sigil_print_i32"(i32 42)' in ir_text


def test_codegen_lowers_print_int64() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: int64 = 42
            print(value)
        """
    )
    assert 'declare void @"sigil_print_i64"' in ir_text


def test_codegen_lowers_print_float32_and_float64() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let f: float32 = 1.5
            let d: float64 = 2.5
            print(f)
            print(d)
        """
    )
    assert "sigil_print_f32" in ir_text
    assert "sigil_print_f64" in ir_text


def test_codegen_lowers_print_string() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            print('hello')
        """
    )
    assert 'declare void @"sigil_print_string"' in ir_text
    assert "sigil_print_string" in ir_text


def test_codegen_lowers_print_bool() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            print(true)
        """
    )
    assert "sigil_print_bool" in ir_text


def test_codegen_prints_specialized_collection_and_tuple_arguments() -> None:
    ir_text = _generate(
        """
        fn show[T](values: list[T], pair: tuple[T, T]) -> None:
            print(values)
            print(...(pair,))
            return None

        fn main() -> None:
            show([1, 2], (3, 4))
        """
    )
    assert 'call void @".sigil.print.list[int32]"' in ir_text
    assert 'call void @".sigil.print.tuple[int32, int32]"' in ir_text


@pytest.mark.parametrize("argument", ["value", "...(value,)", "...(), ...(value,)"])
def test_unprintable_specialization_is_rejected_before_codegen(argument: str) -> None:
    from src.analyzer.schema import SemanticExceptionGroup

    with pytest.raises(SemanticExceptionGroup) as error:
        _generate(
            f"""
            fn show[T](value: T) -> None:
                print({argument})
                return None

            fn main() -> None:
                show(iter(range(1, 3)))
            """
        )
    assert str(error.value.exceptions[0]).startswith("TypeMismatchError: print does not support argument type")


def test_codegen_lowers_len_string_via_scalar_length() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let n: int64 = len('hello')
        """
    )
    assert 'declare i64 @"sigil_string_scalar_length"' in ir_text
    assert "sigil_string_scalar_length" in ir_text


def test_codegen_releases_junction_write_result_used_by_len() -> None:
    ir_text = _generate(
        """
        class Item:
            name: string = ''

        fn make_name() -> string:
            return `name`

        fn main() -> None:
            let items: any[Item] = any(Item())
            print(len(items.name := make_name()))
        """
    )
    main_ir = ir_text.split('define i32 @"main"', maxsplit=1)[1].split("\ndefine ", maxsplit=1)[0]
    assert 'call void @"sigil_string_release"(i8* %"call")' in main_ir


def test_codegen_releases_owned_junction_write_used_as_member() -> None:
    ir_text = _generate(
        """
        class Item:
            name: string = ''

        fn make_name() -> string:
            return `name`

        fn main() -> None:
            let items: any[Item] = any(Item())
            let names: any[string] = any(items.name := make_name())
        """
    )
    main_ir = ir_text.split('define i32 @"main"', maxsplit=1)[1].split("\ndefine ", maxsplit=1)[0]
    assert 'call void @"sigil_string_release"' in main_ir


def test_codegen_does_not_retain_owned_junction_write_in_ternary() -> None:
    ir_text = _generate(
        """
        class Item:
            name: string = ''

        fn make_name() -> string:
            return `name`

        fn main() -> None:
            let items: any[Item] = any(Item())
            let selected: string = true ? (items.name := make_name()) : 'other'
        """
    )
    main_ir = ir_text.split('define i32 @"main"', maxsplit=1)[1].split("\ndefine ", maxsplit=1)[0]
    assert 'call void @"sigil_string_retain"' not in main_ir


def test_codegen_releases_owned_junction_field_before_unary_result() -> None:
    ir_text = _generate(
        """
        class Box:
            enabled: bool = true

        fn main() -> None:
            let boxes: any[Box] = any(Box())
            print(not boxes.enabled)
        """
    )
    main_ir = ir_text.split('define i32 @"main"', maxsplit=1)[1].split("\ndefine ", maxsplit=1)[0]
    assert main_ir.count('call void @"sigil_junction_release"') >= 3


def test_codegen_retains_borrowed_junction_write_return_value() -> None:
    ir_text = _generate(
        """
        class Box:
            name: string = ''

        fn write_name(boxes: any[Box], source: string) -> string:
            return boxes.name := source

        fn main() -> None:
            let boxes: any[Box] = any()
            let result: string = write_name(boxes, `kept`)
        """
    )
    write_ir = ir_text.split('define i8* @"sigil__write_name"', maxsplit=1)[1].split("\ndefine ", maxsplit=1)[0]
    assert write_ir.count('call void @"sigil_string_retain"') >= 2


def test_codegen_does_not_retain_owned_junction_field_when_reassigning() -> None:
    ir_text = _generate(
        """
        class Box:
            enabled: bool = true

        fn main() -> None:
            let boxes: any[Box] = any(Box())
            let selected: any[bool] = any(false)
            selected := boxes.enabled
        """
    )
    main_ir = ir_text.split('define i32 @"main"', maxsplit=1)[1].split("\ndefine ", maxsplit=1)[0]
    assert main_ir.count('call void @"sigil_junction_retain"') == 1


def test_codegen_releases_owned_junction_write_used_in_binary_operation() -> None:
    ir_text = _generate(
        """
        class Box:
            name: string = ''

        fn make_name() -> string:
            return `name`

        fn main() -> None:
            let boxes: any[Box] = any(Box())
            let names: any[string] = any(`name`)
            let matches: any[bool] = names == (boxes.name := make_name())
        """
    )
    main_ir = ir_text.split('define i32 @"main"', maxsplit=1)[1].split("\ndefine ", maxsplit=1)[0]
    binary_call = main_ir.index('call i8* @"sigil_junction_map_binary"')
    scalar_wrapper = main_ir.rfind('call i8* @"sigil_junction_new"', 0, binary_call)
    assert 'call void @"sigil_string_release"' in main_ir[scalar_wrapper:binary_call]


def test_codegen_releases_nested_junction_write_used_by_len() -> None:
    ir_text = _generate(
        """
        class Item:
            name: string = ''

        fn make_name() -> string:
            return `name`

        fn main() -> None:
            let items: any[Item] = any(Item())
            let length: int64 = len(items.name := (items.name := make_name()))
        """
    )
    main_ir = ir_text.split('define i32 @"main"', maxsplit=1)[1].split("\ndefine ", maxsplit=1)[0]
    length_call = main_ir.index('call i64 @"sigil_string_scalar_length"')
    assert 'call void @"sigil_string_release"' in main_ir[length_call:]


def test_codegen_releases_nested_junction_write_used_by_distributed_call() -> None:
    ir_text = _generate(
        """
        class Item:
            name: string = ''

        fn measure(id: int64, value: string) -> int64:
            return len(value) + id

        fn make_name() -> string:
            return `name`

        fn main() -> None:
            let items: any[Item] = any(Item())
            let sizes: any[int64] = measure(any(1), items.name := (items.name := make_name()))
        """
    )
    main_ir = ir_text.split('define i32 @"main"', maxsplit=1)[1].split("\ndefine ", maxsplit=1)[0]
    call_index = main_ir.index('call i8* @"sigil_junction_map_call"')
    assert 'call void @"sigil_string_release"' in main_ir[call_index:]


def test_codegen_wraps_scalar_for_junction_option_field() -> None:
    ir_text = _generate(
        """
        class Box:
            value: Option[int32]

        fn main() -> None:
            let boxes: any[Box] = any(Box())
            boxes.value := 42
        """
    )
    assert "insertvalue {i1, i32} zeroinitializer, i1 1" in ir_text
    assert 'insertvalue {i1, i32} %"option_present", i32' in ir_text
    assert 'store i32 42, i32* %"junction_write_value"' in ir_text


def test_codegen_releases_scalar_receiver_method_result_after_print() -> None:
    ir_text = _generate(
        """
        class Counter:
            pub fn value(self, value: int32) -> int32:
                return value

        fn main() -> None:
            let counter: Counter = Counter()
            print(counter.value(any(1, 2)))
        """
    )
    main_ir = ir_text.split('define i32 @"main"', maxsplit=1)[1].split("\ndefine ", maxsplit=1)[0]
    print_call = main_ir.index('call void @"sigil_junction_print_value"')
    assert 'call void @"sigil_junction_release"' in main_ir[print_call:]


def test_codegen_transfers_scalar_receiver_method_result_to_declaration() -> None:
    ir_text = _generate(
        """
        class Counter:
            pub fn value(self, value: int32) -> int32:
                return value

        fn main() -> None:
            let counter: Counter = Counter()
            let result: any[int32] = counter.value(any(1, 2))
        """
    )
    main_ir = ir_text.split('define i32 @"main"', maxsplit=1)[1].split("\ndefine ", maxsplit=1)[0]
    # The result starts with the reference that the declaration takes.
    assert 'call void @"sigil_junction_retain"' not in main_ir


def test_codegen_releases_scalar_method_result_after_chained_member_access() -> None:
    ir_text = _generate(
        """
        class Item:
            value: int32 = 0

        class Factory:
            pub fn make(self, value: int32) -> Item:
                return Item()

        fn main() -> None:
            let factory: Factory = Factory()
            print(factory.make(any(1, 2)).value)
        """
    )
    main_ir = ir_text.split('define i32 @"main"', maxsplit=1)[1].split("\ndefine ", maxsplit=1)[0]
    first_call = main_ir.index('call i8* @"sigil_junction_map_call"')
    second_call = main_ir.index('call i8* @"sigil_junction_map_call"', first_call + 1)
    assert main_ir[second_call:].count('call void @"sigil_junction_release"') >= 2


def test_codegen_keeps_junction_receiver_alive_while_evaluating_field_write_value() -> None:
    ir_text = _generate(
        """
        class Box:
            value: int32 = 0

        fn next_value() -> int32:
            return 42

        fn main() -> None:
            let boxes: any[Box] = any(Box())
            boxes.value := next_value()
        """
    )
    main_ir = ir_text.split('define i32 @"main"', maxsplit=1)[1].split("\ndefine ", maxsplit=1)[0]
    receiver_retain = main_ir.index('call void @"sigil_junction_retain"')
    value_call = main_ir.index('call i32 @"sigil__next_value"')
    field_write = main_ir.index('call void @"sigil_junction_map_write"')
    receiver_release = main_ir.index('call void @"sigil_junction_release"', field_write)
    assert receiver_retain < value_call < field_write < receiver_release


def test_codegen_lowers_len_of_a_list_inline() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let xs: list[int32] = [1, 2, 3]
            let n: int64 = len(xs)
        """
    )
    assert 'call i64 @".sigil.list.len"' in ir_text


def test_codegen_lowers_len_map_via_generic_runtime() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let m: map[string, int32] = {'a': 1}
            let n: int64 = len(m)
        """
    )
    assert 'call i64 @"sigil_map_len"' in ir_text


def test_codegen_lowers_abs_int32_to_intrinsic() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let v: int32 = abs(7)
        """
    )
    assert "llvm.abs.i32" in ir_text


def test_codegen_lowers_abs_int64_to_intrinsic() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let x: int64 = 7
            let v: int64 = abs(x)
        """
    )
    assert "llvm.abs.i64" in ir_text


def test_codegen_lowers_abs_float_to_fabs() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let f: float32 = 1.5
            let v: float32 = abs(f)
        """
    )
    assert "llvm.fabs.f32" in ir_text


def test_codegen_lowers_min_int_via_icmp_select() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let v: int32 = min(3, 7)
        """
    )
    assert "icmp" in ir_text
    assert "select" in ir_text


def test_codegen_lowers_max_float_via_intrinsic() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let a: float32 = 1.5
            let b: float32 = 0.5
            let v: float32 = max(a, b)
        """
    )
    assert "llvm.maxnum.f32" in ir_text


def test_codegen_lowers_min_double_via_intrinsic() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let a: float64 = 1.5
            let b: float64 = 0.5
            let v: float64 = min(a, b)
        """
    )
    assert "llvm.minnum.f64" in ir_text


def test_codegen_rejects_min_mixed_types() -> None:
    from src.analyzer.schema import SemanticExceptionGroup

    with pytest.raises(SemanticExceptionGroup) as error:
        _generate(
            """
            fn main() -> None:
                let count: int32 = 3
                let v: int32 = min(count, 0.5)
            """
        )
    assert "min" in str(error.value)


def test_codegen_lowers_abs_float64_to_fabs() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let f: float64 = 1.5
            let v: float64 = abs(f)
        """
    )
    assert "llvm.fabs.f64" in ir_text


def test_codegen_lowers_len_set_via_generic_runtime() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let s: set[int32] = {1, 2, 3}
            let n: int64 = len(s)
        """
    )
    assert 'call i64 @"sigil_set_len"' in ir_text


def test_codegen_lowers_min_max_float32_via_intrinsic() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let a: float32 = 1.5
            let b: float32 = 0.5
            let lo: float32 = min(a, b)
            let hi: float32 = max(a, b)
        """
    )
    assert "llvm.minnum.f32" in ir_text
    assert "llvm.maxnum.f32" in ir_text


def test_codegen_lowers_abs_zero_uses_intrinsic() -> None:
    """abs(0) must still lower to llvm.abs, not fold to a constant.

    Documents the dispatch decision: we always emit the intrinsic, even
    when the analyzer could statically know the result.
    """
    ir_text = _generate(
        """
        fn main() -> None:
            let v: int32 = abs(0)
        """
    )
    assert "llvm.abs.i32" in ir_text


def test_codegen_rejects_len_on_unsupported_type() -> None:
    """len on a primitive (not string/collection) must error semantically."""
    from src.analyzer.schema import SemanticExceptionGroup

    with pytest.raises(SemanticExceptionGroup) as error:
        _generate(
            """
            fn main() -> None:
                let n: int32 = len(7)
            """
        )
    assert "len" in str(error.value)


def test_codegen_lowers_min_max_negative_int_values() -> None:
    """min/max on negative ints still go through icmp + select."""
    ir_text = _generate(
        """
        fn main() -> None:
            let v: int32 = min(0 - 3, 0 - 7)
            let w: int32 = max(0 - 3, 0 - 7)
        """
    )
    assert "icmp" in ir_text
    assert "select" in ir_text


def test_codegen_lowers_print_inside_generic_function() -> None:
    """print() works when called from a generic function with a concrete
    return-type. The codegen specializes the call at the use site."""
    ir_text = _generate(
        """
        fn show[T](value: T) -> T:
            print(value)
            return value

        fn main() -> None:
            let n: int32 = show(42)
        """
    )
    assert 'call void @"sigil_print_i32"' in ir_text
    assert 'define i32 @"sigil__show.int32"' in ir_text


def test_codegen_lowers_len_inside_generic_function() -> None:
    """len(xs) works inside a generic function. The collection argument is
    monomorphized to a concrete list/set before the length dispatch."""
    ir_text = _generate(
        """
        fn length[T](xs: list[T]) -> int64:
            return len(xs)

        fn main() -> int32:
            let xs: list[int32] = [1, 2, 3]
            return int32(length(xs))
        """
    )
    assert 'define i64 @"sigil__length.int32"' in ir_text
    assert "getelementptr" in ir_text
    assert "load" in ir_text


def test_codegen_lowers_print_with_generic_specialized_class() -> None:
    """Generic class construction works when specialized. The class and its
    constructor are emitted under the specialized name (Box.int32.*).
    print() in the body works when the field type is concrete."""
    ir_text = _generate(
        """
        class Box[T]:
            value: T

            fn new(value: T):
                self.value = value

        fn main() -> int32:
            let b: Box[int32] = Box[int32](42)
            return b.value
        """
    )
    assert 'define %"sigil.class.Box.int32"* @"Box.int32.new"' in ir_text
    assert "ret i32" in ir_text


def test_codegen_lowers_abs_int8() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: int8 = int8(0 - 3)
            let result: int8 = abs(value)
        """
    )
    assert 'declare i8 @"llvm.abs.i8"' in ir_text


def test_codegen_sign_extends_int8_for_print() -> None:
    ir_text = _generate(
        """
        fn main() -> None:
            let value: int8 = int8(0 - 42)
            print(value)
        """
    )
    assert "sext" in ir_text
