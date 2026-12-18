from textwrap import dedent

import pytest

from conftest import find_all, find_first
from src.analyzer import SemanticAnalyzer
from src import diagnostics
from src.analyzer.types import BOOL, FLOAT32, FLOAT64, INT8, INT64
from src.lexer import Lexer
from src.parser import ASTType, Parser


def analyze(source: str):
    ast = Parser(Lexer("match.sl", dedent(source).splitlines()).tokenize()).parse()
    return SemanticAnalyzer(ast).analyze()


def test_destructuring_in_zero_iteration_loop_does_not_change_integer_fact() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn main() -> None:
    let n = 300
    let other = 2
    loop false:
        (n, other) := (1, 2)
    let small: int8 = n
""")
    assert any("out of range" in str(item) for item in error.value.exceptions)


def test_destructuring_in_conditional_loop_does_not_publish_body_fact() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn inspect(flag: bool) -> None:
    let size = 1
    let other = 0
    loop flag:
        (size, other) := (2, 1)
        break
    let values: array[int32, size] = ![0, 0]
""")
    assert any("compile-time integer" in str(item) for item in error.value.exceptions)


def test_destructuring_in_for_loop_does_not_publish_body_fact() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn inspect(count: int32) -> None:
    let size = 1
    let other = 0
    for i in range(0, count):
        (size, other) := (2, 1)
    let values: array[int32, size] = ![0, 0]
""")
    assert any("compile-time integer" in str(item) for item in error.value.exceptions)


def test_finally_merges_unhandled_error_with_success_facts() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn fail() -> Result[int32, int32]:
    return Err(1)
fn inspect() -> Result[None, int32]:
    let size = 1
    let sink = 0
    try:
        (size, sink) := (2, try fail())
    finally:
        let values: array[int32, size] = ![0, 0]
    return Ok(None)
""")
    assert any("compile-time integer" in str(item) for item in error.value.exceptions)


def test_catch_only_write_does_not_set_fact_on_success_path() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn value() -> Result[int32, string]:
    return Ok(1)
fn inspect() -> Result[None, string]:
    let size = 1
    try:
        let unused = try value()
    catch Err(error):
        size := 2
    let values: array[int32, size] = ![0, 0]
    return Ok(None)
""")
    assert any("compile-time integer" in str(item) for item in error.value.exceptions)


def test_list_or_rest_with_wildcard_fallback_is_accepted() -> None:
    analyze("""fn main() -> int32:
    return match [2]:
        [1] or [..._] => 9
        _ => 0
""")


def test_fixed_tuple_with_class_pattern_allows_required_wildcard() -> None:
    analyze("""class Point:
    pub x: int32 = 1
fn main() -> None:
    match (Point(), 1):
        (Point { x }, y) => print(x)
        _ => print(0)
""")


def test_fixed_tuple_with_irrefutable_record_rejects_unreachable_wildcard() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""record Point:
    x: int32
fn main() -> int32:
    return match (Point { x: 1 }, 2):
        (Point { x }, y) => x
        _ => 0
""")
    assert any("unreachable" in str(item) for item in error.value.exceptions)


def test_aliased_record_in_tuple_rejects_unreachable_wildcard() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""record Point:
    x: int32
fn main() -> int32:
    return match (Point { x: 1 }, 2):
        (Point { x } as point, y) => x
        _ => 0
""")
    assert any("unreachable" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(("kind", "value"), [("int32", "2147483648"), ("int64", "9223372036854775808")])
def test_call_spread_rejects_integer_outside_parameter_range(kind: str, value: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(f"""fn echo(value: {kind}) -> {kind}:
    return value
fn main() -> None:
    print(echo(...({value},)))
""")
    assert any("out of range" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("call", ["print(...(9223372036854775808,))", "echo(...(9223372036854775808,))"])
def test_untyped_call_spread_rejects_out_of_range_integer(call: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(f"""fn echo[T](value: T) -> T:
    return value
fn main() -> None:
    {call}
""")
    assert any("out of range" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(
    "call",
    [
        "abs(...(9223372036854775808,))",
        "min(...(9223372036854775808, 9223372036854775809))",
        "max(...(9223372036854775808, 9223372036854775809))",
    ],
)
def test_builtin_spread_rejects_out_of_range_inferred_integer(call: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(f"""fn main() -> None:
    print({call})
""")
    assert any("out of range" in str(item) for item in error.value.exceptions)


def test_print_spread_rejects_unprintable_junction() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""class Box:
    pub value: int32 = 1
fn main() -> None:
    let values = any(Box())
    let args = (values,)
    print(...args)
""")
    assert any("print does not support junction member type" in str(item) for item in error.value.exceptions)


def test_method_distributes_junction_spread_from_class_field() -> None:
    analyze("""class Counter:
    pub fn add(self, value: int32) -> int32:
        return value + 1
class Holder:
    pub counter: Counter
    pub values: tuple[any[int32, int32]]
fn apply(holder: Holder) -> int32:
    let result = holder.counter.add(...holder.values)
    return 1
""")


def test_destructuring_does_not_narrow_mutable_loop_snapshot() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn main() -> None:
    let count = 0
    let source: int32 = 1
    let target: int8 = 0
    loop count < 2:
        (target,) := (source,)
        source := 300
        count := count + 1
""")
    assert any("Cannot assign int32 to int8" in str(item) for item in error.value.exceptions)


def test_skipped_postfix_does_not_enable_unsafe_narrowing() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn main() -> None:
    let n = 128
    let present: Option[int32] = 1
    let ignored = present ?? n--
    let narrowed: int8 = n
""")
    assert any("int8" in str(item) for item in error.value.exceptions)


def test_skipped_postfix_statement_preserves_array_length() -> None:
    analyze("""fn main() -> None:
    let size = 3
    if false:
        size--
    let values: array[int32, size] = ![1, 2, 3]
""")


def test_skipped_try_destructuring_preserves_array_length() -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: skipped writes do not change facts.
    analyze("""fn main() -> None:
    let size = 3
    if false:
        try:
            (size,) := (4,)
        finally:
            print(0)
    let values: array[int32, size] = ![1, 2, 3]
""")


@pytest.mark.parametrize("branch", ["else", "else if true"])
def test_skipped_else_branch_preserves_array_length(branch: str) -> None:
    analyze(f"""fn main() -> None:
    let size = 3
    if true:
        print(0)
    {branch}:
        size--
    let values: array[int32, size] = ![1, 2, 3]
""")


def test_unreachable_else_if_condition_does_not_change_fact() -> None:
    analyze("""fn main() -> None:
    let size = 3
    if true:
        print(0)
    else if size++ == 3:
        print(1)
    let values: array[int32, size] = ![1, 2, 3]
""")


def test_identical_conditional_writes_preserve_fact() -> None:
    analyze("""fn read(flag: bool) -> None:
    let size = 3
    if flag:
        size++
    else:
        size++
    let values: array[int32, size] = ![1, 2, 3, 4]
fn main() -> None:
    read(true)
""")


def test_condition_postfix_updates_fact_on_both_paths() -> None:
    analyze("""fn main() -> None:
    let size = 3
    if size++ == 0:
        print(0)
    else:
        print(1)
    let values: array[int32, size] = ![1, 2, 3, 4]
""")


def test_skipped_nested_condition_preserves_fact() -> None:
    analyze("""fn main() -> None:
    let size = 3
    if false:
        if size++ == 3:
            print(1)
    let values: array[int32, size] = ![1, 2, 3]
""")


@pytest.mark.parametrize(
    "statement",
    ["loop size++ < 4:\n            print(1)", "match size++:\n            _ => print(1)"],
)
def test_skipped_nested_subject_preserves_fact(statement: str) -> None:
    analyze(f"""fn main() -> None:
    let size = 3
    if false:
        {statement}
    let values: array[int32, size] = ![1, 2, 3]
""")


def test_skipped_match_expression_preserves_fact() -> None:
    analyze("""fn main() -> None:
    let size = 3
    if false:
        let unused = match size++:
            _ => 0
    let values: array[int32, size] = ![1, 2, 3]
""")


@pytest.mark.parametrize("operator", ["==", "<"])
def test_comparison_right_postfix_updates_fact(operator: str) -> None:
    analyze(f"""fn main() -> None:
    let size = 3
    if 0 {operator} size++:
        print(1)
    let values: array[int32, size] = ![1, 2, 3, 4]
""")


def test_mixed_call_arguments_do_not_replay_postfix_facts() -> None:
    analyze("""fn consume(a: int32, b: int32) -> None:
    print(a + b)
fn main() -> None:
    let n = 1
    consume(n++, ...((n := 2),))
    let values: array[int32, n] = ![1, 2]
""")


def test_nested_call_argument_does_not_replay_postfix_facts() -> None:
    analyze("""fn identity(value: int32) -> int32:
    return value
fn consume(a: int32, b: int32) -> None:
    print(a + b)
fn main() -> None:
    let n = 1
    consume(identity(n++), ...((n := 2),))
    let values: array[int32, n] = ![1, 2]
""")


def test_call_argument_postfix_updates_destructured_length_once() -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: destructured bindings keep flow facts.
    analyze("""fn consume(value: int32) -> None:
    print(value)
    return None
fn main() -> None:
    let (size,) = (2,)
    consume(abs(size++))
    let values: array[int32, size] = ![1, 2, 3]
""")


def test_contextual_result_argument_updates_destructured_length_once() -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: call arguments preserve flow facts.
    analyze("""protocol Sized:
    length: int32
fn main() -> None:
    let table: map[int32, Result[Result[int32, Sized], Sized]] = {}
    let (size,) = (2,)
    table.get(key=1, default=Ok(Ok(size++)))
    let values: array[int32, size] = ![1, 2, 3]
""")


def test_long_module_alias_chain_keeps_scalar_gate() -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: module constants keep short-circuit facts.
    aliases = "".join(f"let flag{i} = flag{i - 1}\n" for i in range(1, 1201))
    result = analyze(f"let flag0 = false\n{aliases}let gated = true or flag1200\n")
    assert result["symbols"]["gated"].type == BOOL


def test_catch_does_not_observe_uncommitted_destructuring_facts() -> None:
    analyze("""fn fail() -> Result[int32, string]:
    return Err('failed')
fn inspect() -> Result[None, string]:
    let size = 1
    let sink = 0
    try:
        (size, sink) := (2, try fail())
    catch Err(error):
        let values: array[int32, size] = ![0]
    return Ok(None)
""")


def test_catch_observes_rhs_side_effect_before_failure() -> None:
    analyze("""fn fail() -> Result[int32, string]:
    return Err('failed')
fn inspect() -> Result[None, string]:
    let size = 1
    let sink = 0
    try:
        (size, sink) := (size++, try fail())
    catch Err(error):
        let values: array[int32, size] = ![0, 0]
    return Ok(None)
""")


def test_junction_logical_operand_updates_fact() -> None:
    analyze("""fn main() -> None:
    let size = 3
    if false and any(size++ == 3, true):
        print(1)
    let values: array[int32, size] = ![1, 2, 3, 4]
""")


def test_invalid_nested_spread_reports_semantic_error() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""fn f(xs: list[int64]) -> int64:
    return xs.get(0)
fn main() -> None:
    print(f(...([...1],)))
""")
    assert any("List spread requires a list source" in str(item) for item in error.value.exceptions)


def test_nested_condition_in_unknown_branch_does_not_create_fact() -> None:
    with pytest.raises(ExceptionGroup):
        analyze("""fn read(flag: bool) -> None:
    let size = 3
    if flag:
        if size++ == 3:
            print(1)
    let values: array[int32, size] = ![1, 2, 3, 4]
""")


@pytest.mark.parametrize(("left", "op"), [("false", "and"), ("true", "or")])
def test_short_circuit_condition_preserves_fact(left: str, op: str) -> None:
    analyze(f"""fn main() -> None:
    let size = 3
    if {left} {op} size++ == 3:
        print(1)
    let values: array[int32, size] = ![1, 2, 3]
""")


def test_skipped_constructor_branch_preserves_fact() -> None:
    analyze("""class Counter:
    value: int32
    fn new(value: int32):
        let size = 3
        if true:
            print(1)
        else:
            size--
        let values: array[int32, size] = ![1, 2, 3]
        self.value = value
""")


def test_returned_branch_does_not_change_continuing_fact() -> None:
    analyze("""fn read(flag: bool) -> None:
    let size = 3
    if flag:
        size--
        return None
    let values: array[int32, size] = ![1, 2, 3]
""")


@pytest.mark.parametrize(
    "function",
    [
        "fn unused(value: int32 = size++) -> None:\n    return None",
        "fn unused() -> None:\n    (size,) := (4,)",
    ],
)
def test_uncalled_function_does_not_update_outer_facts(function: str) -> None:
    analyze(f"""let size = 3
{function}
fn main() -> None:
    let values: array[int32, size] = ![1, 2, 3]
""")


def test_final_tuple_rest_accepts_irrefutable_class_pattern() -> None:
    analyze("""class Box:
    pub value: int32 = 1
fn main() -> int32:
    let pair = (Box(), 2)
    return match pair:
        (Box { value }, ...rest) => value
""")


def test_destructuring_assignment_accepts_int64_literal_and_immutable_constant() -> None:
    analyze("""fn main() -> None:
    const source = 2
    let wide: int64 = 0
    let narrow: int8 = 0
    (wide, narrow) := (2147483648, source)
""")


def test_destructuring_assignment_narrows_immutable_constant_expression() -> None:
    analyze("""fn main() -> None:
    const source = 2
    let narrow: int8 = 0
    (narrow,) := (source + 1,)
""")


def test_destructuring_assignment_accepts_negative_int64_literal() -> None:
    analyze("""fn main() -> None:
    let wide: int64 = 0
    (wide,) := (-2147483649,)
""")


def test_match_expression_unifies_arm_result_types() -> None:
    result = analyze(
        """
        fn main() -> None:
            let value: int32 = 1
            let label: string = match value:
                1 => 'one'
                _ => 'other'
        """
    )

    declaration = result["body"][0].children[1]
    assert str(result["node_types"][id(declaration)]) == "string"


def test_match_guard_requires_bool() -> None:
    source = """
    fn main() -> None:
        let value: int32 = 1
        let label = match value:
            1 if 1 => 'one'
            _ => 'other'
    """

    try:
        analyze(source)
    except ExceptionGroup as error:
        assert any("bool" in str(item) for item in error.exceptions)
    else:
        raise AssertionError("expected semantic error")


def test_struct_pattern_checks_class_fields() -> None:
    analyze(
        """
        class Point:
            x: int32 = 1

        fn classify(value: Point) -> int32:
            return match value:
                Point{x} => x
                _ => 0
        """
    )


def test_range_binding_is_visible_to_guard_and_arm() -> None:
    analyze(
        """
        fn classify(value: int32) -> string:
            return match value:
                1..=10 as number if number % 2 == 0 => 'even'
                _ => 'other'
        """
    )


@pytest.mark.parametrize("start", ["001", "-007", "-0x2"])
def test_match_range_accepts_signed_and_padded_integer_endpoints(start: str) -> None:
    analyze(f"""fn classify(value: int32) -> int32:
    return match value:
        {start}..=0xA => 1
        _ => 0
""")


def test_or_pattern_requires_same_bindings_in_each_alternative() -> None:
    source = """
    fn classify(value: int32) -> string:
        return match value:
            (1 as first) or (2 as second) => 'value'
            _ => 'other'
    """

    with pytest.raises(ExceptionGroup) as error:
        analyze(source)

    assert any("same bindings" in str(item) for item in error.value.exceptions)


def test_match_rejects_duplicate_bindings_in_one_pattern() -> None:
    source = """
    fn classify(value: tuple[int32, int32]) -> int32:
        return match value:
            (number, number) => number
            _ => 0
    """

    with pytest.raises(ExceptionGroup) as error:
        analyze(source)

    assert any("bound more than once" in str(item) for item in error.value.exceptions)


def test_match_rejects_duplicate_struct_fields() -> None:
    source = """
    class Point:
        x: int32 = 1

    fn classify(value: Point) -> int32:
        return match value:
            Point{x: 1, x: 2} => 1
            _ => 0
    """

    with pytest.raises(ExceptionGroup) as error:
        analyze(source)

    assert any("appears more than once" in str(item) for item in error.value.exceptions)


def test_match_rejects_non_integer_range_endpoints() -> None:
    source = """
    fn classify(value: int32, start: int32) -> int32:
        return match value:
            -start..=2 => 1
            _ => 0
    """

    with pytest.raises(ExceptionGroup) as error:
        analyze(source)

    assert any("range endpoints" in str(item) for item in error.value.exceptions)
    assert diagnostics.build_diagnostic(error.value.exceptions[0], "match.sl")["code"] == "type-mismatch"


def test_match_rejects_irrefutable_pattern_before_later_arm() -> None:
    source = """
    fn classify(value: int32) -> int32:
        return match value:
            number => number
            1 => 1
            _ => 0
    """

    with pytest.raises(ExceptionGroup) as error:
        analyze(source)

    assert any("unreachable" in str(item) for item in error.value.exceptions)


def test_match_rejects_descending_range_pattern() -> None:
    source = """
    fn classify(value: int32) -> int32:
        return match value:
            5..=1 => 1
            _ => 0
    """

    with pytest.raises(ExceptionGroup) as error:
        analyze(source)

    assert any("must not exceed" in str(item) for item in error.value.exceptions)
    assert diagnostics.build_diagnostic(error.value.exceptions[0], "match.sl")["code"] == "type-mismatch"


def test_final_tuple_rest_accepts_irrefutable_or_alternative(parse):
    ast = parse("""fn main() -> int32:
    let pair = (1, 2)
    return match pair:
        (1 or _, ...tail) => 1
""")
    SemanticAnalyzer(ast).analyze()


def test_class_match_rejects_named_record_rest_with_diagnostic(parse):
    ast = parse("""class Box:
    pub value: int32 = 1
record Rest:
    value: int32
fn main() -> int32:
    let box = Box()
    return match box:
        Box { ...value: Rest } => 1
        _ => 0
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("Record rest requires a record subject" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(
    ("arms", "message"),
    [
        ("        1 => 'one'\n", "must end with a bare '_' wildcard arm"),
        ("        1 => 'one'\n        _ if false => 'other'\n", "must be unguarded"),
    ],
)
def test_analyzer_requires_final_catch_all_for_plain_subjects(arms: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("fn main() -> None:\n    let value = 1\n    let out = match value:\n" + arms + "    print(out)\n")
    assert any(message in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(
    ("subject", "kind", "patterns"),
    [
        ("int64", INT64, ["0", "-3", "5000000000", "-10..=-5"]),
        ("int8", INT8, ["-128", "127", "1..=5"]),
        ("float64", FLOAT64, ["1.0", "-2.5", "3"]),
        ("float32", FLOAT32, ["1", "-2.5"]),
    ],
)
def test_numeric_literal_pattern_takes_subject_type(subject: str, kind, patterns: list[str]) -> None:
    # docs/examples/02-intermediate/14-match.sl
    arms = "".join(f"        {pattern} => 1\n" for pattern in patterns)
    result = analyze(f"fn classify(value: {subject}) -> int32:\n    return match value:\n{arms}        _ => 0\n")

    match = find_first(result["body"][0], ASTType.MATCH_EXPRESSION)
    patterns = [arm.children[0] for arm in match.children[1:-1]]
    endpoints = [child for pattern in patterns if pattern.type == ASTType.RANGE_PATTERN for child in pattern.children]
    literals = [pattern for pattern in patterns if pattern.type != ASTType.RANGE_PATTERN] + endpoints
    assert {result["node_types"][id(literal)] for literal in literals} == {kind}


def test_numeric_literal_field_pattern_takes_record_field_type() -> None:
    # docs/examples/02-intermediate/14-match.sl
    result = analyze("""
    record R:
        n: int64
        f: float64

    fn classify(r: R) -> int32:
        return match r:
            R { n: -1, f: 0.5 } => 1
            R { n: 3 } => 2
            _ => 0
    """)

    fields = find_all(result["body"][1], ASTType.STRUCT_PATTERN)
    types = [result["node_types"][id(field.children[0])] for pattern in fields for field in pattern.children]
    assert types == [INT64, FLOAT64, INT64]


@pytest.mark.parametrize(
    ("subject", "pattern", "message"),
    [
        ("int8", "300", "Value 300 out of range for int8"),
        ("int8", "-129", "Value -129 out of range for int8"),
        ("int32", "1.5", "Match pattern type does not match subject"),
        ("byte", "3", "Match pattern type does not match subject"),
        ("int64", "1..=2.5", "Match range endpoints must match the integer subject type"),
    ],
)
def test_numeric_literal_pattern_rejects_value_the_subject_cannot_hold(
    subject: str, pattern: str, message: str
) -> None:
    # docs/examples/02-intermediate/14-match.sl
    with pytest.raises(ExceptionGroup) as error:
        analyze(f"""
        fn classify(value: {subject}) -> int32:
            return match value:
                {pattern} => 1
                _ => 0
        """)

    assert any(message in str(item) for item in error.value.exceptions)
