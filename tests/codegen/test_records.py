from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.codegen.base import CodegenError
from src.lexer import Lexer
from src.parser import Parser


def _generate(source: str) -> str:
    tokens = Lexer("records.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()
    return CodeGenerator(analysis).generate()


def test_codegen_lowers_record_layout_default_and_field_read() -> None:
    ir_text = _generate(
        dedent(
            """
            record Point:
                x: int32
                y: int32 = 7

            fn main() -> int32:
                let point: Point = Point { x: 5 }
                return point.y
            """
        )
    )

    assert '%"sigil.record.Point" = type {i32, i32}' in ir_text
    assert 'insertvalue %"sigil.record.Point"' in ir_text
    assert 'extractvalue %"sigil.record.Point"' in ir_text


def test_codegen_lowers_generic_record_specialization_and_structural_equality() -> None:
    ir_text = _generate(
        dedent(
            """
            record Box[T]:
                value: T

            fn main() -> int32:
                let left: Box[int32] = Box[int32] { value: 3 }
                let right: Box[int32] = Box[int32] { value: 3 }
                if left == right:
                    return left.value
                return 0
            """
        )
    )

    assert '%"sigil.record.Box.int32" = type {i32}' in ir_text
    assert ".sigil.typeops." in ir_text
    assert "call i1" in ir_text


def test_codegen_lowers_nested_record_field_access() -> None:
    ir_text = _generate(
        dedent(
            """
            record Inner:
                value: int32

            record Outer:
                inner: Inner

            fn main() -> int32:
                let outer: Outer = Outer { inner: Inner { value: 9 } }
                return outer.inner.value
            """
        )
    )

    assert 'extractvalue %"sigil.record.Outer"' in ir_text
    assert 'extractvalue %"sigil.record.Inner"' in ir_text


def test_codegen_discovers_record_layouts_from_function_signatures_and_nested_fields() -> None:
    ir_text = _generate(
        dedent(
            """
            record Outer:
                inner: Inner[int32]

            record Inner[T]:
                value: T

            record Pair[T]:
                value: T

            fn consume(value: Outer, pair: Pair[int32]) -> None:
                return

            fn main() -> None:
                return
            """
        )
    )

    assert '%"sigil.record.Outer" = type' in ir_text
    assert '%"sigil.record.Inner.int32" = type {i32}' in ir_text
    assert '%"sigil.record.Pair.int32" = type {i32}' in ir_text


def test_codegen_does_not_route_generic_class_equality_through_record_typeops() -> None:
    ir_text = _generate(
        dedent(
            """
            class Box[T]:
                value: T

                fn new(value: T):
                    self.value = value

            fn main() -> int32:
                let left: Box[int32] = Box[int32](1)
                let right: Box[int32] = Box[int32](1)
                if left == right:
                    return 1
                return 0
            """
        )
    )

    assert 'icmp eq %"sigil.class.Box.int32"*' in ir_text


def test_codegen_rejects_typeops_for_record_with_unsupported_field() -> None:
    source = dedent(
        """
        record Bad:
            callback: Callable[int32, int32]

        fn main() -> int32:
            let left: Bad = Bad { callback: lambda value: int32 -> int32 => value }
            let right: Bad = Bad { callback: lambda value: int32 -> int32 => value }
            if left == right:
                return 1
            return 0
        """
    )
    tokens = Lexer("records.sl", source.splitlines()).tokenize()
    analysis = SemanticAnalyzer(Parser(tokens).parse()).analyze()

    with pytest.raises(CodegenError, match="TypeOps does not support"):
        CodeGenerator(analysis).generate()


def test_codegen_does_not_retain_owned_record_field_literals_twice() -> None:
    ir_text = _generate(
        dedent(
            """
            class Box:
                value: int32

                fn new(value: int32):
                    self.value = value

            record Holder:
                item: Box = Box(1)

            fn main() -> None:
                let default_holder: Holder = Holder {}
                let supplied_holder: Holder = Holder { item: Box(2) }
            """
        )
    )

    assert 'call void @"sigil_class_retain"' not in ir_text
