"""Contracts for reserved syntax that is documented but not parser-supported."""

from collections.abc import Callable
from typing import Any

import pytest

from conftest import find_all, find_first
from src.parser import ASTType


def future(reason: str) -> pytest.MarkDecorator:
    return pytest.mark.xfail(strict=True, reason=reason)


def test_indexed_for_binds_index_and_value(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    for idx, value in items:\n        print(idx, value)\n")
    loop = find_first(ast, ASTType.FOR_STATEMENT)
    assert loop is not None
    assert [child.value for child in loop.children[:2]] == ["idx", "value"]


def test_indexed_for_rejects_more_than_two_bindings(parse: Callable[[str], dict[str, Any]]) -> None:
    with pytest.raises(ExceptionGroup):
        parse("fn main() -> None:\n    for a, b, c in items:\n        print(a, b, c)\n")


def test_try_statement_parses_catches_and_finally(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "fn main() -> None:\n"
        "    try:\n"
        "        let value = parse('42')\n"
        "    catch Err(error):\n"
        "        print(error)\n"
        "    finally:\n"
        "        print('finished')\n"
    )

    statement = find_first(ast, ASTType.TRY_STATEMENT)
    assert statement is not None
    assert len(statement.value) == 1
    assert [clause.type for clause in statement.children] == [ASTType.CATCH_CLAUSE, ASTType.FINALLY_CLAUSE]
    catch = statement.children[0]
    assert catch.value.type == ASTType.RESULT_PATTERN
    assert catch.value.value == "Err"
    assert catch.value.children[0].value == "error"


def test_try_statement_parses_catch_as_binding(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("try:\n    let value: int32 = try Err('bad')\ncatch as error:\n    print(error)\n")

    catch = find_first(ast, ASTType.CATCH_CLAUSE)
    assert catch is not None
    assert catch.value.type == ASTType.IDENTIFIER
    assert catch.value.value == "error"


def test_try_statement_parses_pattern_as_binding(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("try:\n    let value: int32 = try Err('bad')\ncatch Err(error) as failure:\n    print(error)\n")

    catch = find_first(ast, ASTType.CATCH_CLAUSE)
    assert catch is not None
    assert catch.value.type == ASTType.BINDING_PATTERN
    assert catch.value.value == "failure"


def test_result_patterns_parse_in_match_arms(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "fn main() -> None:\n"
        "    match compute():\n"
        "        Ok(value) => print(value)\n"
        "        Err(error) => print(error)\n"
        "        _ => print('unknown')\n"
    )

    match = find_first(ast, ASTType.MATCH_STATEMENT)
    assert match is not None
    assert [arm.children[0].type for arm in match.children[:2]] == [ASTType.RESULT_PATTERN, ASTType.RESULT_PATTERN]
    assert [arm.children[0].value for arm in match.children[:2]] == ["Ok", "Err"]


def test_record_declaration_and_named_construction(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("record Person:\n    name: string\n\nlet person = Person { name: 'Ana' }\n")
    assert find_first(ast, "RecordDeclaration") is not None


def test_protocol_declaration_with_self_type(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("protocol Comparable:\n    fn compare(self, other: Self) -> int32\n")
    assert find_first(ast, "ProtocolDeclaration") is not None


def test_abstract_class_declaration(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("abstract class Shape:\n    fn area(self) -> float64:\n        pass\n")
    declaration = find_first(ast, "ClassDeclaration")
    assert declaration is not None
    assert declaration.metadata["is_abstract"] is True
    assert declaration.children[0].value.is_abstract is True


def test_abstract_method_requires_body_marker_and_preserves_typed_signature(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("abstract class Shape:\n    fn scale(self, factor: float64) -> float64:\n        ...\n")
    declaration = find_first(ast, "ClassDeclaration")
    assert declaration is not None
    method = declaration.children[0].value.fn
    assert method.params[1].name == "factor"
    assert method.params[1].value == "FLOAT64"
    assert declaration.children[0].value.is_abstract is True


def test_parser_rejects_explicit_protocol_implementation_syntax(parse: Callable[[str], dict[str, Any]]) -> None:
    with pytest.raises(ExceptionGroup):
        parse("class User:\n    implements Named\n")
    with pytest.raises(ExceptionGroup):
        parse("class User:\n    impl Named\n")


def test_abstract_class_allows_concrete_method_body(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("abstract class Shape:\n    fn scale(self, factor: float64) -> float64:\n        return factor\n")
    declaration = find_first(ast, "ClassDeclaration")
    assert declaration is not None
    assert declaration.children[0].value.is_abstract is False


def test_abstract_method_requires_colon_and_body(parse: Callable[[str], dict[str, Any]]) -> None:
    with pytest.raises(ExceptionGroup):
        parse("abstract class Shape:\n    fn area(self) -> float64\n")


def test_abstract_method_preserves_method_type_parameters(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("abstract class Mapper:\n    fn transform[U](self, value: U) -> U:\n        ...\n")
    declaration = find_first(ast, "ClassDeclaration")
    assert declaration is not None
    method = declaration.children[0].value.fn
    assert method.type_parameters == ("U",)
    assert method.params[1].type_name == "U"


def test_multiple_inheritance_parser_preserves_declared_base_order(parse: Callable[[str], dict[str, Any]]) -> None:
    """Parser stores bases in declaration order; C3 ordering happens in the analyzer."""
    ast = parse(
        "class Root:\n    pub root: int32\n\n"
        "class Left(Root):\n    pub left: int32\n\n"
        "class Right(Root):\n    pub right: int32\n\n"
        "class Diamond(Left, Right):\n    pub value: int32\n"
    )
    diamond = next(decl for decl in ast["body"] if decl.value == "Diamond")
    assert diamond.metadata["bases"] == ("Left", "Right")
    left = next(decl for decl in ast["body"] if decl.value == "Left")
    assert left.metadata["bases"] == ("Root",)


@future("docs/examples/03-advanced/17-result-and-try.sl: sum types and try")
def test_result_type_try_propagation(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "type Result[T, E] =\n"
        "    | Ok(value: T)\n"
        "    | Err(error: E)\n\n"
        "fn compute() -> Result[int32, string]:\n"
        "    let value = try parse('42')\n"
        "    return Ok(value)\n"
    )
    assert find_first(ast, "TypeDeclaration") is not None


@future("docs/examples/04-expert/20-effects.sl: effect declarations and handlers")
def test_effect_declaration_and_handler(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "effect IO:\n"
        "    fn request(url: string) -> string\n\n"
        "fn fetch(url: string) -> string & {IO}:\n"
        "    return perform IO.request(url)\n"
    )
    assert find_first(ast, "EffectDeclaration") is not None


@future("docs/examples/04-expert/20-effects.sl: resume and abort")
def test_effect_handler_resume_and_abort(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "handle fetch(url):\n"
        "    effect IO.request(value) => resume 'fallback'\n"
        "    effect Error.raise(error) => abort error\n"
    )
    assert find_first(ast, "HandleExpression") is not None
    clauses = find_all(ast, "HandlerClause")
    assert [clause.value for clause in clauses] == ["IO.request", "Error.raise"]
    assert [clause.children[-1].type for clause in clauses] == ["ResumeExpression", "AbortExpression"]
    assert [clause.children[-1].children[0].value for clause in clauses] == ["fallback", "error"]


@future("docs/examples/04-expert/21-async-await.sl: async and await syntax")
def test_async_and_await(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "async fn fetch_user(id: int32) -> string:\n"
        "    return await fetch(id)\n\n"
        "async fn main() -> None:\n"
        "    print(await fetch_user(1))\n"
    )
    assert len(ast["body"]) == 2
    assert all(
        "Async" in str(node.type)
        or node.metadata.get("is_async")
        or getattr(node.value, "is_async", False)
        for node in ast["body"]
    )
    awaits = find_all(ast, "AwaitExpression")
    assert len(awaits) == 2
    assert [node.children[0].value for node in awaits] == ["fetch", "fetch_user"]


@future("docs/examples/04-expert/21b-generators.sl: yield and yield from")
def test_generator_yield_and_delegation(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "fn counter(start: int32) -> Iterator[int32]:\n"
        "    yield start\n"
        "    yield from [start + 1, start + 2]\n"
    )
    assert find_first(ast, "YieldStatement") is not None
    delegation = find_first(ast, "YieldFromStatement")
    assert delegation is not None
    assert delegation.children[0].type == ASTType.LIST_LITERAL


@future("docs/examples/04-expert/22-regions-and-defer.sl: region allocation and cleanup")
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


@future("docs/examples/04-expert/23-linear-types.sl: usage qualifiers")
def test_linear_and_affine_annotations(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "fn main() -> None:\n"
        "    linear let file: File = open('data.txt')\n"
        "    affine let buffer: Buffer = load_buffer()\n"
    )
    assert find_first(ast, "LinearType") is not None


def test_any_and_all_junctions(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "fn main() -> None:\n"
        "    let possible: any[int32] = any(1, 2, 3)\n"
        "    let guaranteed: all[int32] = all(1, 2, 3)\n"
    )
    assert find_first(ast, ASTType.JUNCTION_LITERAL) is not None
    declaration = find_first(ast, ASTType.VARIABLE_DECLARATION)
    assert declaration is not None
    assert declaration.value.declared_type.type == ASTType.JUNCTION_TYPE


def test_custom_numeric_literal_declaration(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("record Meter:\n    value: float64\n\nliteral m: Meter = Meter { value: $value }\n")
    assert find_first(ast, "LiteralDeclaration") is not None


def test_literal_declaration_parses_payload_placeholder(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("literal m: float64 = $value * $value\n")

    declaration = find_first(ast, ASTType.LITERAL_DECLARATION)

    assert declaration is not None
    assert declaration.value == "m"
    assert find_first(declaration, ASTType.NUMERIC_VALUE_PLACEHOLDER) is not None


def test_unicode_letter_is_valid_literal_suffix(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("literal mètre: float64 = $value\n")

    declaration = find_first(ast, ASTType.LITERAL_DECLARATION)

    assert declaration is not None
    assert declaration.value == "mètre"


def test_literal_suffix_rejects_non_identifier_characters(parse: Callable[[str], dict[str, Any]]) -> None:
    with pytest.raises(ExceptionGroup) as error:
        parse("literal m🙂: float64 = $value\n")

    assert any("must use identifier characters" in str(item) for item in error.value.exceptions)


def test_custom_numeric_use_rejects_non_identifier_suffix_characters(parse: Callable[[str], dict[str, Any]]) -> None:
    with pytest.raises(ExceptionGroup):
        parse("fn main() -> None:\n    let value = 10m🙂\n")


def test_custom_numeric_literal_keeps_suffix_and_numeric_payload(
    parse: Callable[[str], dict[str, Any]],
) -> None:
    ast = parse("fn main() -> None:\n    let length = 10m\n")

    custom_literal = find_first(ast, ASTType.CUSTOM_NUMERIC_LITERAL)

    assert custom_literal is not None
    assert custom_literal.value == "m"
    assert custom_literal.children[0].value == "10"


def test_export_literal_declaration_parses(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("export literal m: float64 = $value\n")

    assert find_first(ast, ASTType.LITERAL_DECLARATION) is not None


@pytest.mark.parametrize("suffix", ["_m", "🙂"])
def test_literal_suffix_must_start_with_identifier_letter(
    parse: Callable[[str], dict[str, Any]], suffix: str
) -> None:
    with pytest.raises(ExceptionGroup) as error:
        parse(f"literal {suffix}: float64 = $value\n")

    assert any("Numeric literal suffix must use identifier characters" in str(item) for item in error.value.exceptions)


def test_unary_minus_marks_custom_payload_but_parentheses_escape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let payload = - 10m\n    let result = -(10m)\n")
    unary_nodes = [node.children[0] for node in find_all(ast, ASTType.VARIABLE_DECLARATION)]
    payload_minus = unary_nodes[0]
    result_minus = unary_nodes[1]

    assert payload_minus.metadata["negate_custom_payload"] is True
    assert result_minus.children[0].metadata["parenthesized"] is True


@future("docs/examples/04-expert/24-hot-reload.sl: live and reloadable")
def test_hot_reload_declarations(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "live const cache: map[string, int32] = {}\n\n"
        "reloadable fn process(key: string) -> int32:\n"
        "    let next: int32 = cache.get(key, 0) + 1\n"
        "    cache.set(key, next)\n"
        "    return next\n"
    )
    assert find_first(ast, "ReloadableFunctionDeclaration") is not None


@future("docs/examples/04-expert/25-macros.sl: hygienic macro syntax")
def test_hygienic_macro_quote_and_unquote(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("macro fn unless(condition, body):\n    return quote:\n        if not $condition:\n            $body\n")
    assert find_first(ast, "MacroDeclaration") is not None


def test_match_guard_or_pattern_and_binding(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse(
        "match code:\n"
        "    404 or 410 => 'not found'\n"
        "    400..=500 as n if n % 2 == 0 => 'even error'\n"
        "    _ => 'other'\n"
    )
    assert find_first(ast, "MatchStatement") is not None


def test_try_expression_parses(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let value = try parse('42')\n")
    assert find_first(ast, "TryExpression") is not None


def test_match_pattern_binding_uses_as(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("match value:\n    1..=10 as n => n\n    _ => 0\n")
    binding = find_first(ast, ASTType.BINDING_PATTERN)
    assert binding is not None
    assert binding.value == "n"


def test_match_pattern_binding_rejects_walrus(parse: Callable[[str], dict[str, Any]]) -> None:
    with pytest.raises(ExceptionGroup):
        parse("match value:\n    n := 1..=10 => n\n    _ => 0\n")


def test_match_tuple_and_object_destructuring(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("match value:\n    (x, 0) => x\n    Person { name, age: 18..=30 } => name\n    _ => 'other'\n")
    assert find_first(ast, "TuplePattern") is not None


def test_match_rejects_nonfinal_wildcard(parse: Callable[[str], dict[str, Any]]) -> None:
    with pytest.raises(ExceptionGroup):
        parse("match value:\n    _ => 'first'\n    1 => 'unreachable'\n")


def test_match_can_initialize_a_binding(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("fn main() -> None:\n    let label = match code:\n        0 => 'zero'\n        _ => 'other'\n")
    assert find_first(ast, "MatchExpression") is not None


def test_try_expression_wraps_call(parse: Callable[[str], dict[str, Any]]) -> None:
    """`try` accepts a call expression as its operand."""
    ast = parse("fn main() -> None:\n    let value = try parse('42')\n")
    node = find_first(ast, ASTType.TRY_EXPRESSION)
    assert node is not None
    inner = node.children[0]
    assert inner.type == ASTType.CALL_EXPRESSION
    assert inner.value == "parse"


def test_try_expression_rejects_postfix_question(parse: Callable[[str], dict[str, Any]]) -> None:
    """Postfix `?` propagation was removed; the parser must reject it."""
    with pytest.raises(ExceptionGroup):
        parse("fn main() -> None:\n    let value = parse('42')?\n")


def test_try_does_not_consume_ternary(parse: Callable[[str], dict[str, Any]]) -> None:
    """`?` keeps its ternary role even after `try`; the ternary is parsed as the outer shape."""
    ast = parse("fn main() -> None:\n    let value = (try parse('42')) ? 1 : 0\n")
    node = find_first(ast, ASTType.TERNARY_EXPRESSION)
    assert node is not None


def test_match_binding_with_tuple_pattern(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("match value:\n    (x, y) as pair => pair\n    _ => 0\n")
    binding = find_first(ast, ASTType.BINDING_PATTERN)
    assert binding is not None
    assert binding.value == "pair"
    assert binding.children[0].type == ASTType.TUPLE_PATTERN


def test_match_binding_with_or_pattern(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("match value:\n    1 or 2 as n => n\n    _ => 0\n")
    binding = find_first(ast, ASTType.BINDING_PATTERN)
    assert binding is not None
    assert binding.value == "n"
    assert binding.children[0].type == ASTType.OR_PATTERN


def test_match_binding_pattern_preserves_inner_shape(parse: Callable[[str], dict[str, Any]]) -> None:
    ast = parse("match value:\n    400..=500 as n => n\n    _ => 0\n")
    binding = find_first(ast, ASTType.BINDING_PATTERN)
    assert binding is not None
    assert binding.value == "n"
    assert binding.children[0].type == ASTType.RANGE_PATTERN


def test_match_binding_rejects_walrus_with_specific_error(parse: Callable[[str], dict[str, Any]]) -> None:
    """`n := pattern` in a match arm is rejected. Surface the `WALRUS` token."""
    with pytest.raises(ExceptionGroup) as exc_info:
        parse("match value:\n    n := 1..=10 => n\n    _ => 0\n")
    messages = [str(e) for e in exc_info.value.exceptions]
    assert any(":=" in msg or "WALRUS" in msg for msg in messages)


# ----- Final wildcard enforcement -----


def _match_parser_errors(parse: Callable[[str], dict[str, Any]], source: str) -> list[str]:
    with pytest.raises(ExceptionGroup) as exc_info:
        parse(source)
    return [str(e) for e in exc_info.value.exceptions]


def test_match_requires_final_wildcard(parse: Callable[[str], dict[str, Any]]) -> None:
    """A match block without a final `_ => ...` arm is rejected with the spec-aligned message."""
    messages = _match_parser_errors(parse, "match value:\n    1 => 1\n")
    assert any("bare '_' wildcard arm" in msg for msg in messages)


def test_match_rejects_wildcard_inside_or_pattern(parse: Callable[[str], dict[str, Any]]) -> None:
    """`_ or x` is rejected; `_` is only valid as the bare final arm."""
    messages = _match_parser_errors(parse, "match value:\n    _ or 1 => 1\n    _ => 0\n")
    assert any("only valid as the final arm" in msg for msg in messages)


def test_match_rejects_wildcard_inside_tuple_pattern(parse: Callable[[str], dict[str, Any]]) -> None:
    """A wildcard inside a tuple pattern is rejected."""
    messages = _match_parser_errors(parse, "match value:\n    (a, _) => a\n    _ => 0\n")
    assert any("only valid as the final arm" in msg for msg in messages)


def test_match_rejects_wildcard_inside_binding(parse: Callable[[str], dict[str, Any]]) -> None:
    """A binding around a wildcard pattern is rejected."""
    messages = _match_parser_errors(parse, "match value:\n    _ as value => value\n    _ => 0\n")
    assert any("only valid as the final arm" in msg for msg in messages)


def test_match_rejects_guarded_final_wildcard(parse: Callable[[str], dict[str, Any]]) -> None:
    """A guard on the final wildcard defeats the catch-all; the parser rejects it."""
    messages = _match_parser_errors(parse, "match value:\n    _ if false => 1\n")
    assert any("must be unguarded" in msg for msg in messages)


def test_match_rejects_grouped_final_wildcard(parse: Callable[[str], dict[str, Any]]) -> None:
    """`(_)` must not bypass the bare-wildcard requirement."""
    messages = _match_parser_errors(parse, "match value:\n    (_) => 1\n")
    assert any("must appear bare" in msg for msg in messages)


def test_match_rejects_empty_arm_block(parse: Callable[[str], dict[str, Any]]) -> None:
    """An indented match block with no arms triggers a non-fatal parser error."""
    source = "fn main() -> None:\n    match x:\n        1 => 1\n"
    with pytest.raises(ExceptionGroup) as exc_info:
        parse(source)
    assert any("bare '_' wildcard arm" in str(e) for e in exc_info.value.exceptions)


# ----- Tuple trailing comma -----


def test_tuple_pattern_accepts_trailing_comma(parse: Callable[[str], dict[str, Any]]) -> None:
    """`(x, y,)` is accepted as a tuple pattern with a trailing comma."""
    ast = parse("match value:\n    (x, y,) => x\n    _ => 0\n")
    node = find_first(ast, ASTType.TUPLE_PATTERN)
    assert node is not None
    assert len(node.children) == 2


def test_single_element_tuple_with_trailing_comma(parse: Callable[[str], dict[str, Any]]) -> None:
    """`(x,)` is a 1-tuple pattern; the trailing comma distinguishes it from a grouped pattern."""
    ast = parse("match value:\n    (x,) => x\n    _ => 0\n")
    node = find_first(ast, ASTType.TUPLE_PATTERN)
    assert node is not None
    assert len(node.children) == 1


def test_grouped_pattern_is_not_a_tuple(parse: Callable[[str], dict[str, Any]]) -> None:
    """`(x)` is grouped, not a tuple; the match arm pattern stays an identifier pattern."""
    ast = parse("match value:\n    (x) => x\n    _ => 0\n")
    node = find_first(ast, ASTType.MATCH_ARM)
    assert node is not None
    pattern = node.children[0]
    assert pattern.type == ASTType.IDENTIFIER_PATTERN
    assert pattern.value == "x"
