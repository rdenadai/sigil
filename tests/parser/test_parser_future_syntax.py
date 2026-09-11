"""Contracts for reserved syntax that is documented but not parser-supported."""

from collections.abc import Callable
from typing import Any

import pytest

from conftest import find_first
from src.parser import ASTType


def future(reason: str) -> pytest.MarkDecorator:
    return pytest.mark.xfail(strict=True, reason=reason)


def test_indexed_for_binds_index_and_value(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> none:\n    for idx, value in items:\n        print(idx, value)\n")
    loop = find_first(ast, ASTType.FOR_STATEMENT)
    assert loop is not None
    assert [child.value for child in loop.children[:2]] == ["idx", "value"]


def test_indexed_for_rejects_more_than_two_bindings(parse: Callable[[str], dict[str, Any]]) -> None:
    with pytest.raises(ExceptionGroup):
        parse("fn main() -> none:\n    for a, b, c in items:\n        print(a, b, c)\n")


@future("docs/lang/03-advanced/records.md: record declarations")
def test_record_declaration_and_named_construction(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("record Person:\n    name: string\n\nlet person = Person { name: 'Ana' }\n")
    assert find_first(ast, "RecordDeclaration") is not None


@future("docs/lang/03-advanced/protocols.md: protocol declarations")
def test_protocol_declaration_with_self_type(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("protocol Comparable:\n    fn compare(self, other: Self) -> int32\n")
    assert find_first(ast, "ProtocolDeclaration") is not None


@future("docs/lang/02-intermediate/11-classes.md: abstract class declarations")
def test_abstract_class_declaration(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("abstract class Shape:\n    fn area(self) -> float64\n")
    assert find_first(ast, "AbstractClassDeclaration") is not None


@future("docs/lang/02-intermediate/11-classes.md: C3 MRO and multiple inheritance")
def test_multiple_inheritance_preserves_declared_mro(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "class Root:\n    pub root: int32\n\n"
        "class Left(Root):\n    pub left: int32\n\n"
        "class Right(Root):\n    pub right: int32\n\n"
        "class Diamond(Left, Right):\n    pub value: int32\n"
    )
    diamond = find_first(ast, "ClassDeclaration")
    assert diamond is not None
    assert diamond.value.parents == ["Diamond", "Left", "Right", "Root"]


@future("docs/lang/02-intermediate/11-classes.md: inconsistent C3 hierarchy")
def test_inconsistent_multiple_inheritance_is_rejected(parse: Callable[[str], dict[str, Any]]) -> None:
    with pytest.raises(ExceptionGroup):
        parse(
            "class A:\n    pub value: int32\n\n"
            "class B(A):\n    pub b: int32\n\n"
            "class C(A):\n    pub c: int32\n\n"
            "class Invalid(B, C, A):\n    pub invalid: int32\n"
        )


@future("docs/lang/03-advanced/result-and-try.md: sum types and try")
def test_result_type_try_propagation(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "type Result[T, E] =\n"
        "    | Ok(value: T)\n"
        "    | Err(error: E)\n\n"
        "fn compute() -> Result[int32, string]:\n"
        "    let value = parse('42')?\n"
        "    return Ok(value)\n"
    )
    assert find_first(ast, "TypeDeclaration") is not None


@future("docs/lang/04-expert/effects.md: effect declarations and handlers")
def test_effect_declaration_and_handler(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "effect IO:\n"
        "    fn request(url: string) -> string\n\n"
        "fn fetch(url: string) -> string & {IO}:\n"
        "    return perform IO.request(url)\n"
    )
    assert find_first(ast, "EffectDeclaration") is not None


@future("docs/lang/04-expert/effects.md: resume and abort")
def test_effect_handler_resume_and_abort(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "handle fetch(url):\n"
        "    effect IO.request(value) => resume 'fallback'\n"
        "    effect Error.raise(error) => abort error\n"
    )
    assert find_first(ast, "HandleExpression") is not None


@future("docs/lang/04-expert/async-await-yield.md: async syntax")
def test_async_await_and_yield(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "async fn fetch_user(id: int32) -> User:\n"
        "    let response = await http_get('/users/{id}')\n"
        "    return await parse_json(response)\n\n"
        "fn counter(start: int32) -> Generator[int32]:\n"
        "    yield start\n"
    )
    assert find_first(ast, "AsyncFunctionDeclaration") is not None


@future("docs/lang/04-expert/regions.md: region allocation and cleanup")
def test_region_alloc_defer_and_escape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "fn process(path: string) -> Image:\n"
        "    region scratch:\n"
        "        defer log('release scratch')\n"
        "        errdefer log('load failed')\n"
        "        let buffer: Buffer = alloc scratch, Buffer { size: 1024 }\n"
        "        return to_heap extract_thumbnail(buffer)\n"
    )
    assert find_first(ast, "RegionExpression") is not None


@future("docs/lang/04-expert/linear-types.md: usage qualifiers")
def test_linear_and_affine_annotations(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "fn main() -> none:\n"
        "    let file: linear File = open('data.txt')\n"
        "    let buffer: affine Buffer = load_buffer()\n"
    )
    assert find_first(ast, "LinearType") is not None


@future("docs/lang/03-advanced/junctions.md: any/all junctions")
def test_any_and_all_junctions(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "fn main() -> none:\n"
        "    let possible: any[int32] = any(1, 2, 3)\n"
        "    let guaranteed: all[int32] = all(1, 2, 3)\n"
    )
    assert find_first(ast, "JunctionExpression") is not None


@future("docs/lang/03-advanced/custom-numeric-literals.md: literal declarations")
def test_custom_numeric_literal_declaration(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "record Meter:\n"
        "    value: float64\n\n"
        "literal m: Meter = Meter { value: $value }\n"
    )
    assert find_first(ast, "LiteralDeclaration") is not None


@future("docs/lang/04-expert/hot-reload.md: live and reloadable")
def test_hot_reload_declarations(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "live var cache: map[string, int32] = {}\n\n"
        "reloadable fn process(key: string) -> int32:\n"
        "    return cache.get(key).unwrap_or(0) + 1\n"
    )
    assert find_first(ast, "ReloadableFunctionDeclaration") is not None


@future("docs/lang/04-expert/macros.md: hygienic macro syntax")
def test_hygienic_macro_quote_and_unquote(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "macro `unless`(condition, body):\n"
        "    return quote {\n"
        "        if not #condition:\n"
        "            #body\n"
        "    }\n"
    )
    assert find_first(ast, "MacroDeclaration") is not None


def test_match_guard_or_pattern_and_binding(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "match code:\n"
        "    404 or 410 => 'not found'\n"
        "    n := 400..=500 if n % 2 == 0 => 'even error'\n"
        "    _ => 'other'\n"
    )
    assert find_first(ast, "MatchStatement") is not None


def test_match_tuple_and_object_destructuring(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "match value:\n"
        "    (x, 0) => x\n"
        "    Person { name, age: 18..=30 } => name\n"
        "    _ => 'other'\n"
    )
    assert find_first(ast, "TuplePattern") is not None


def test_match_rejects_nonfinal_wildcard(parse: Callable[[str], dict[str, Any]]) -> None:
    with pytest.raises(ExceptionGroup):
        parse("match value:\n    _ => 'first'\n    1 => 'unreachable'\n")


def test_match_can_initialize_a_binding(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "fn main() -> none:\n"
        "    let label = match code:\n"
        "        0 => 'zero'\n"
        "        _ => 'other'\n"
    )
    assert find_first(ast, "MatchExpression") is not None
