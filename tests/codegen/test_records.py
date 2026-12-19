from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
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


def test_codegen_uses_record_layout_size_and_alignment_for_typeops() -> None:
    ir_text = _generate(
        dedent(
            """
            record Triple:
                first: int32
                second: int32
                third: int32

            fn main() -> None:
                let values: list[Triple] = [Triple { first: 1, second: 2, third: 3 }]
            """
        )
    )

    marker = '@".sigil.typeops.Triple" = internal constant'
    descriptor = ir_text[ir_text.index(marker) :]
    assert "i64 12, i64 4" in descriptor


def test_codegen_allows_repeated_sibling_record_fields() -> None:
    ir_text = _generate(
        dedent(
            """
            record Leaf:
                value: int32

            record Pair:
                left: Leaf
                right: Leaf

            fn main() -> int32:
                let pair: Pair = Pair { left: Leaf { value: 1 }, right: Leaf { value: 1 } }
                if pair == pair:
                    return 1
                return 0
            """
        )
    )

    assert "sigil.typeops.Pair.equal" in ir_text


def test_codegen_releases_managed_record_fields_on_reassignment() -> None:
    ir_text = _generate(
        dedent(
            """
            record Holder:
                item: list[int32]

            fn main() -> None:
                let old: list[int32] = [1]
                let holder: Holder = Holder { item: old }
                holder := Holder { item: [2] }
            """
        )
    )

    assert ir_text.count('call void @"sigil_list_release"') >= 3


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


def test_codegen_compares_generic_class_identity_ids() -> None:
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

    assert "icmp eq i64" in ir_text


def test_analyzer_rejects_record_with_unsupported_field() -> None:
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
    with pytest.raises(Exception):
        SemanticAnalyzer(Parser(tokens).parse()).analyze()


def test_codegen_does_not_retain_owned_record_field_literals_twice() -> None:
    ir_text = _generate(
        dedent(
            """
            record Holder:
                item: list[int32] = [1]

            fn main() -> None:
                let default_holder: Holder = Holder {}
                let supplied_holder: Holder = Holder { item: [2] }
            """
        )
    )

    assert 'call void @"sigil_class_retain"' not in ir_text


# Coverage program: docs/examples/03-advanced/15-records.sl
def test_codegen_accepts_record_literals_inside_and_or_and_ternary_operands() -> None:
    ir_text = _generate(
        dedent(
            """
            record A:
                key: int32
                tag: string = 'x'

            fn f(a: A) -> bool:
                return a.key == 1

            fn main() -> None:
                let s: set[A] = {A { key: 1 }}
                let b = f(A { key: 1 }) and true
                let c = s.contains(A { key: 1 }) or false
                let d = (b ? A { key: 2 } : A { key: 3 }).key
            """
        )
    )

    assert 'insertvalue %"sigil.record.A"' in ir_text
