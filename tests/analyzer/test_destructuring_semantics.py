"""Semantic coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError
from src.analyzer.types import UnknownType


def _bindings_without_type(analyzer, *names: str) -> bool:
    symbols = [scope.lookup(name) for name in names for scope in analyzer.scopes if scope.contains_local(name)]
    return all(isinstance(symbol.type, UnknownType) for symbol in symbols)


def test_destructuring_assignment_validates_existing_mutable_names(parse):
    ast = parse("""fn main() -> None:
    let a = 1
    let b = 2
    (a, b) := (b, a)
    print(a)
    print(b)
""")
    SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize(("value", "valid"), [("2147483647", True), ("2147483648", False)])
def test_coalesce_checks_integer_literal_range(parse, value, valid):
    ast = parse(f"""fn main() -> None:
    let absent: Option[int32] = None
    print(absent ?? {value})
""")
    if valid:
        SemanticAnalyzer(ast).analyze()
    else:
        with pytest.raises(ExceptionGroup) as error:
            SemanticAnalyzer(ast).analyze()
        assert any("out of range" in str(item) for item in error.value.exceptions)


def test_coalesce_fallback_assignment_is_not_definite(parse):
    ast = parse("""fn main() -> None:
    let step = 1
    let present: Option[int32] = 1
    let ignored = present ?? (step := 0)
    let values = range(0, 5, step)
""")
    SemanticAnalyzer(ast).analyze()


def test_safe_call_argument_assignment_is_not_definite(parse):
    ast = parse("""class Counter:
    pub fn add(self, value: int32) -> int32:
        return value + 1
fn main() -> None:
    let step = 1
    let counter: Option[Counter] = None
    let ignored = counter?.add(step := 0)
    let values = range(0, 5, step)
""")
    SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize("expression", ["present ?? (n := 1)", "counter?.add(n := 1)"])
def test_conditional_assignment_does_not_allow_unsafe_narrowing(parse, expression):
    ast = parse(f"""class Counter:
    pub fn add(self, value: int32) -> int32:
        return value + 1
fn main() -> None:
    let n = 300
    let present: Option[int32] = 1
    let counter: Option[Counter] = None
    let ignored = {expression}
    let narrowed: int8 = n
""")
    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(ast).analyze()


def test_conditional_module_assignment_does_not_fix_array_signature_to_skipped_value(parse):
    ast = parse("""let size = 1
let present: Option[int32] = 1
let ignored = present ?? (size := 2)
fn accept(values: array[int32, size]) -> int32:
    return 0
fn main() -> None:
    accept(![1, 2])
""")
    with pytest.raises((ExceptionGroup, SemanticError)):
        SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize(
    "pattern,subject",
    [
        ("[first, ...first]", "[1, 2]"),
        ("[first]", "1"),
        ("[first] or [second]", "[1]"),
    ],
)
def test_list_match_rejects_invalid_bindings_and_subjects(parse, pattern, subject):
    ast = parse(f"fn main() -> None:\n    match {subject}:\n        {pattern} => print(1)\n        _ => print(0)\n")
    with pytest.raises((ExceptionGroup, SemanticError)):
        SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize("pattern", ["(first, second)", "(first, second, ...tail)", "(first,)"])
def test_variadic_tuple_match_rejects_unsupported_shapes(parse, pattern):
    ast = parse(f"""fn inspect(values: tuple[int32, ...]) -> None:
    match values:
        {pattern} => print(1)
        _ => print(0)
    return None
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("Variadic tuple match requires one head and a rest" in str(item) for item in error.value.exceptions)


def test_final_tuple_rest_pattern_must_be_irrefutable(parse):
    ast = parse("""fn main() -> None:
    match (1, 2):
        (1, ...tail) => print(1)
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("Final tuple pattern must be irrefutable" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("field, valid", [("x", True), ("x: 1", False)])
def test_final_tuple_rest_accepts_only_irrefutable_record_fields(parse, field, valid):
    ast = parse(f"""record Point:
    x: int32
fn main() -> int32:
    let values = (Point {{ x: 1 }}, 2)
    return match values:
        (Point {{ {field} }}, ...tail) => 1
""")
    if valid:
        SemanticAnalyzer(ast).analyze()
    else:
        with pytest.raises(ExceptionGroup) as error:
            SemanticAnalyzer(ast).analyze()
        assert any("Final tuple pattern must be irrefutable" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("source", ["1", "(1, 2)", "{1, 2}"])
def test_list_spread_requires_a_list(parse, source):
    ast = parse(f"fn main() -> None:\n    let values = [...{source}]\n")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("List spread requires a list source" in str(item) for item in error.value.exceptions)


def test_list_spread_joins_the_types_like_other_elements(parse):
    ast = parse("""fn main() -> None:
    let numbers = [1, 2]
    let values: list[Union[int32, string]] = [...numbers, 'text']
""")
    SemanticAnalyzer(ast).analyze()


def test_list_spread_rejects_incompatible_element_types(parse):
    ast = parse("""fn main() -> None:
    let numbers = [1, 2]
    let values: list[string] = [...numbers, 'text']
""")
    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(ast).analyze()


def test_call_spread_binds_fixed_tuple_and_defaults(parse):
    ast = parse("""fn add(left: int32, right: int32) -> int32:
    return left + right
fn main() -> None:
    let values = (1, 2)
    print(add(...values))
""")
    SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize("source", ["[1, 2]", "1"])
def test_call_spread_rejects_non_tuple_source(parse, source):
    ast = parse(f"""fn add(left: int32, right: int32) -> int32:
    return left + right
fn main() -> None:
    print(add(...{source}))
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("Call spread requires a fixed tuple" in str(item) for item in error.value.exceptions)


def test_call_spread_rejects_variadic_tuple(parse):
    ast = parse("""fn add(left: int32, right: int32) -> int32:
    return left + right
fn inspect(values: tuple[int32, ...]) -> int32:
    return add(...values)
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("Call spread requires a fixed tuple" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("builtin", ["print", "len", "abs", "iter", "next", "to_list"])
@pytest.mark.parametrize("values", ["()", "(1, 2)"])
def test_builtin_spread_rejects_wrong_arity(parse, builtin, values):
    ast = parse(f"fn main() -> None:\n    {builtin}(...{values})\n")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any(f"{builtin} spread requires a one-element tuple" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(("builtin", "values"), [("min", "(1,)"), ("max", "(1, 2, 3)"), ("min", "(1, 'x')")])
def test_minmax_spread_rejects_invalid_arguments(parse, builtin, values):
    ast = parse(f"fn main() -> None:\n    {builtin}(...{values})\n")
    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize("builtin", ["take", "skip"])
@pytest.mark.parametrize("values", ["([1, 2],)", "([1, 2], 'bad')", "([1, 2], 1, 2)"])
def test_adapter_spread_rejects_invalid_arguments(parse, builtin, values):
    ast = parse(f"fn main() -> None:\n    let cursor = {builtin}(...{values})\n")
    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize("builtin", ["transform", "filter"])
@pytest.mark.parametrize("values", ["([1, 2],)", "([1, 2], 1)", "([1, 2], 1, 2)"])
def test_callback_adapter_spread_rejects_invalid_arguments(parse, builtin, values):
    ast = parse(f"fn main() -> None:\n    let cursor = {builtin}(...{values})\n")
    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize(
    ("builtin", "values"),
    [
        ("reduce", "([1, 2], 0)"),
        ("reduce", "([1, 2], 0, 1)"),
        ("each", "([1, 2],)"),
        ("each", "([1, 2], 1)"),
    ],
)
def test_terminal_spread_rejects_invalid_arguments(parse, builtin, values):
    ast = parse(f"fn main() -> None:\n    let result = {builtin}(...{values})\n")
    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize("constructor", ["Ok", "Err"])
@pytest.mark.parametrize("values", ["()", "(1, 2)"])
def test_result_constructor_spread_rejects_invalid_arity(parse, constructor, values):
    ast = parse(f"""fn main() -> None:
    let result: Result[int32, int32] = {constructor}(...{values})
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any(f"{constructor} spread requires a one-element tuple" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(
    ("expression", "message"),
    [
        ("1 ?? 2", "Left operand of ?? must be Option"),
        ("value ?? 'wrong'", "Fallback type of ?? must match Option payload"),
    ],
)
def test_coalesce_rejects_invalid_types(parse, expression, message):
    ast = parse(f"fn main() -> None:\n    let value: Option[int32] = 1\n    let result = {expression}\n")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any(message in str(item) for item in error.value.exceptions)


def test_safe_member_rejects_non_option_receiver(parse):
    ast = parse("""record User:
    name: string
fn main() -> None:
    let value = User { name: 'name' }
    let result = value?.name
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("Receiver of ?. must be Option" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("source", ["1", "Other { value: 1 }"])
def test_record_spread_requires_same_nominal_record(parse, source):
    ast = parse(f"""record Box:
    value: int32
record Other:
    value: int32
fn main() -> None:
    let result = Box {{ ...{source} }}
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("Record spread requires the same nominal record type" in str(item) for item in error.value.exceptions)


def test_record_spread_rejects_different_generic_specialization(parse):
    ast = parse("""record Box[T]:
    value: T
fn main() -> None:
    let source = Box[int32] { value: 1 }
    let result = Box[string] { ...source }
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("Record spread requires the same specialized type" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("statement", ["(a, a) := (1, 2)", "(a, missing) := (1, 2)", "(a, b) := (1, 2)"])
def test_destructuring_assignment_rejects_invalid_destinations(parse, statement):
    ast = parse(f"""fn main() -> None:
    let a = 1
    const b = 2
    {statement}
""")
    with pytest.raises((ExceptionGroup, SemanticError)):
        SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize("target", ["first", "second", "rest"])
def test_const_destructuring_rejects_reassignment(parse, target):
    value = "(3,)" if target == "rest" else "3"
    ast = parse(f"""fn main() -> None:
    const (first, (second, ...rest)) = (1, (2, 4))
    {target} := {value}
""")
    with pytest.raises((ExceptionGroup, SemanticError)) as error:
        SemanticAnalyzer(ast).analyze()
    assert "constant" in str(error.value).lower() or "immutable" in str(error.value).lower()


def test_const_destructuring_allows_rebinding_let(parse):
    ast = parse("""fn main() -> None:
    let (value,) = (1,)
    value := 2
    const (other,) = (value,)
    print(other)
""")
    SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize("target", ["x", "vertical"])
def test_const_record_pattern_rejects_reassignment(parse, target):
    ast = parse(f"""record Point:
    x: int32
    y: int32
fn main() -> None:
    const Point {{ x, y: vertical }} = Point {{ x: 1, y: 2 }}
    {target} := 3
""")
    with pytest.raises((ExceptionGroup, SemanticError)) as error:
        SemanticAnalyzer(ast).analyze()
    assert "constant" in str(error.value).lower()


def test_ternary_preserves_selected_branch_constant(parse):
    ast = parse("""let source = 3
let (_, size) = (true ? (source := 4) : (source := 5), source)
let items: array[int32, source] = ![1, 2, 3, 4]
fn main() -> int32:
    return size
""")
    SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize(
    "source",
    [
        "let (size, ...tail) = (1, (2, 3), (4, 5))\n",
        "let size = 1\nlet (callback) = lambda size: int32 -> int32 => (size := 4)\n",
        "let size = 1\n",
    ],
)
def test_signature_constant_respects_pattern_scope_and_order(parse, source):
    after = "let (_, _) = (size := 4, 0)\n" if source == "let size = 1\n" else ""
    ast = parse(
        source
        + "fn length(values: array[int32, size]) -> int32:\n    return int32(values.len())\n"
        + after
        + "fn main() -> int32:\n    return length(![1])\n"
    )
    SemanticAnalyzer(ast).analyze()


def test_tuple_binding_is_not_integer_signature_constant(parse):
    ast = parse("""fn length(values: array[int32, size]) -> int32:
    return int32(values.len())
let (size) = (1, 2, 3)
fn main() -> int32:
    return length(![1, 2, 3])
""")
    with pytest.raises((ExceptionGroup, SemanticError)):
        SemanticAnalyzer(ast).analyze()


def test_tuple_rest_bindings_are_available(parse):
    ast = parse("""
fn main() -> int32:
    let (first, ...rest) = (1, 2, 3)
    return first
""")
    SemanticAnalyzer(ast).analyze()


def test_record_bindings_are_available(parse):
    ast = parse("""
record Point:
    x: int32
    y: int32
fn main() -> int32:
    let Point { x, y: height } = Point { x: 1, y: 2 }
    return x + height
""")
    SemanticAnalyzer(ast).analyze()


def test_class_pattern_binds_accessible_fields(parse):
    ast = parse("""class Point:
    x: int32 = 1
fn main() -> None:
    let Point { x } = Point()
    print(x)
""")
    SemanticAnalyzer(ast).analyze()


def test_class_pattern_rejects_downcast(parse):
    ast = parse("""class Base:
    pub x: int32 = 1
class Derived(Base):
    pub y: int32 = 2
fn read(value: Base) -> None:
    let Derived { y } = value
    return None
fn main() -> None:
    read(Base())
""")
    with pytest.raises((ExceptionGroup, SemanticError)):
        SemanticAnalyzer(ast).analyze()


def test_class_pattern_assignment_writes_existing_bindings(parse):
    ast = parse("""class Point:
    pub x: int32 = 1
fn main() -> None:
    let x = 0
    Point { x } := Point()
""")
    SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            "class Point:\n    pub x: int32 = 1\nfn main() -> None:\n    const x = 0\n    Point { x } := Point()\n",
            "Cannot assign to constant variable 'x'",
        ),
        (
            "class Point:\n    pub x: int32 = 1\nfn main() -> None:\n    let x = ''\n    Point { x } := Point()\n",
            "Cannot assign int32 to string",
        ),
        (
            "class Base:\n    pub x: int32 = 1\nclass Point(Base):\n    pub y: int32 = 2\n"
            "fn read(value: Base) -> None:\n    let y = 0\n    Point { y } := value\n",
            "Class pattern does not match subject",
        ),
        (
            "class Box:\n    pub value: int32\n    fn new(value: int32):\n        let before = 0\n"
            "        Box { value: before } := self\n        self.value = value\n",
            "read before constructor initialization",
        ),
    ],
)
def test_class_pattern_assignment_rejects_invalid_destinations(parse, source, message):
    with pytest.raises((ExceptionGroup, SemanticError)) as error:
        SemanticAnalyzer(parse(source)).analyze()
    errors = error.value.exceptions if isinstance(error.value, ExceptionGroup) else (error.value,)
    assert any(message in str(item) for item in errors), errors


@pytest.mark.parametrize(
    "source",
    [
        "fn main() -> None:\n    let (a, b, ...rest) = (1,)\n",
    ],
)
def test_invalid_rest_subject_is_rejected(parse, source):
    with pytest.raises((ExceptionGroup, SemanticError)) as error:
        SemanticAnalyzer(parse(source)).analyze()
    assert "Tuple pattern does not match subject tuple" in str(error.value)


def test_variadic_head_and_optional_tail_are_typed(parse):
    ast = parse("""fn inspect(values: tuple[int32, ...]) -> Option[tuple[int32, ...]]:
    let (head, ...tail) = values
    print(head)
    return tail
fn main() -> None:
    inspect((1,))
""")
    SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize(
    "statement",
    [
        "let (...whole,) = values",
        "let whole = values\n    (...whole,) := values",
        "let whole = match values:\n        (...rest,) => rest",
    ],
)
def test_variadic_rest_only_pattern_binds_whole_tuple(parse, statement):
    ast = parse(f"""fn inspect(values: tuple[int32, ...]) -> tuple[int32, ...]:
    {statement}
    let (..._,) = whole
    return whole
""")
    SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize("fields", ["other: int32", "port: string", "port: int32\n    extra: int32"])
def test_record_rest_rejects_destination_with_wrong_fields_or_types(parse, fields):
    ast = parse(f"""record Config:
    host: string
    port: int32
record Settings:
    {fields}
fn main() -> None:
    let Config {{ host, ...rest: Settings }} = Config {{ host: 'h', port: 42 }}
""")
    with pytest.raises((ExceptionGroup, SemanticError)) as error:
        SemanticAnalyzer(ast).analyze()
    assert "exactly the remaining fields and types" in str(error.value)


@pytest.mark.parametrize("pattern", ["(a, b)", "(a, b, ...rest)", "(a,)"])
def test_variadic_declaration_rejects_patterns_without_guaranteed_shape(parse, pattern):
    ast = parse(f"""fn inspect(values: tuple[int32, ...]) -> None:
    let {pattern} = values
    return None
""")
    with pytest.raises((ExceptionGroup, SemanticError)):
        SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize("pattern", ["(x, ...x)", "(x, x)", "(x, y, z)"])
def test_invalid_tuple_bindings_are_rejected(parse, pattern):
    ast = parse(f"fn main() -> None:\n    let {pattern} = (1, 2)\n")
    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(ast).analyze()


def test_generic_record_fields_are_substituted(parse):
    ast = parse("""
record Box[T]:
    value: T
fn main() -> int32:
    let Box { value } = Box[int32] { value: 42 }
    return value
""")
    SemanticAnalyzer(ast).analyze()


def test_empty_fixed_tuple_does_not_satisfy_nonempty_variadic_type(parse):
    ast = parse("""
fn main() -> None:
    let values: tuple[int32, ...] = ()
""")
    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(ast).analyze()


def test_unresolved_initializer_is_rejected(parse):
    ast = parse("""fn main() -> None:
    let (items, _) = ([], 0)
""")
    with pytest.raises(ExceptionGroup, match="Semantic analysis errors"):
        SemanticAnalyzer(ast).analyze()


def test_invalid_initializer_publishes_bindings_without_a_type(parse):
    ast = parse("""fn main() -> None:
    let (good, bad) = (1, missing)
    print(good)
""")
    analyzer = SemanticAnalyzer(ast)
    with pytest.raises(ExceptionGroup) as exc:
        analyzer.analyze()
    # The later use of `good` is not an error of its own.
    [message] = [str(error) for error in exc.value.exceptions]
    assert "Undefined variable 'missing'" in message
    assert _bindings_without_type(analyzer, "good", "bad")


def test_duplicate_nested_binding_publishes_no_type(parse):
    ast = parse("""fn main() -> None:
    let (first, (other, first)) = (1, (2, 3))
""")
    analyzer = SemanticAnalyzer(ast)
    with pytest.raises(ExceptionGroup) as exc:
        analyzer.analyze()
    assert any("bound more than once" in str(error) for error in exc.value.exceptions)
    assert _bindings_without_type(analyzer, "first", "other")


def test_grouped_binding_supports_compile_time_array_length(parse):
    ast = parse("""fn main() -> None:
    let (size) = 3
    let values: array[int32, size] = ![1, 2, 3]
""")
    SemanticAnalyzer(ast).analyze()


def test_tuple_binding_supports_compile_time_array_length(parse):
    ast = parse("""fn main() -> None:
    let (size,) = (3,)
    let values: array[int32, size] = ![1, 2, 3]
""")
    SemanticAnalyzer(ast).analyze()


def test_tuple_constant_preserves_value_before_later_mutation(parse):
    ast = parse("""fn main() -> None:
    let source = 3
    let (size, _) = (source, source := 4)
    let values: array[int32, size] = ![1, 2, 3]
""")
    SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize(("initial", "later", "valid"), [(1, 3, True), (3, 1, False)])
def test_tuple_range_uses_value_before_later_mutation(parse, initial, later, valid):
    ast = parse(f"""fn main() -> int32:
    let source = {initial}
    let (value, _) = (source * 1000000000, source := {later})
    return value
""")
    if valid:
        SemanticAnalyzer(ast).analyze()
    else:
        with pytest.raises(ExceptionGroup) as exc:
            SemanticAnalyzer(ast).analyze()
        assert any("out of range" in str(error) for error in exc.value.exceptions)


def test_leading_zero_integer_in_tuple_analyzes(parse):
    SemanticAnalyzer(parse("fn make() -> tuple[int32]:\n    return (01,)\n")).analyze()


@pytest.mark.parametrize("literal", ["-0x2pair", "-0o2pair", "-0b10pair"])
def test_signed_radix_custom_tuple_literals_analyze(parse, literal):
    ast = parse(f"literal pair: tuple[int32] = ($value,)\nfn main() -> None:\n    let value = {literal}\n")
    SemanticAnalyzer(ast).analyze()


def test_global_tuple_binding_supports_function_array_length(parse):
    ast = parse("""let (size,) = (3,)
fn length(values: array[int32, size]) -> int32:
    return 3
fn main() -> None:
    print(length(![1, 2, 3]))
""")
    SemanticAnalyzer(ast).analyze()


def test_grouped_self_alias_cannot_be_captured(parse):
    ast = parse("""fn identity(value: int32) -> int32:
    return value
class Box:
    value: int32 = 42
    operation: Callable[int32, int32] = identity
    fn install() -> None:
        let (alias) = self
        self.operation := lambda value: int32 -> int32 => alias.value + value
fn main() -> None:
    let box = Box()
    box.install()
""")
    with pytest.raises(ExceptionGroup) as exc:
        SemanticAnalyzer(ast).analyze()
    assert any("Lambdas cannot capture self" in str(error) for error in exc.value.exceptions)


def test_grouped_global_binding_supports_function_array_length(parse):
    ast = parse("""let (size) = 3
fn length(values: array[int32, size]) -> int32:
    return 3
fn main() -> None:
    print(length(![1, 2, 3]))
""")
    SemanticAnalyzer(ast).analyze()


def test_grouped_none_is_not_an_unrepresentable_value(parse):
    ast = parse("""fn main() -> None:
    let (value) = None
""")
    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize("value", ["9223372036854775808", "3.5e39"])
def test_grouped_numeric_literals_reject_out_of_range_values(parse, value):
    ast = parse(f"fn main() -> None:\n    let (value) = {value}\n")
    with pytest.raises(ExceptionGroup) as exc:
        SemanticAnalyzer(ast).analyze()
    assert any("out of range" in str(error) for error in exc.value.exceptions)


@pytest.mark.parametrize(
    "binding",
    ["(value,) = (9223372036854775808,)", "(...value,) = (9223372036854775808,)", "((value,),) = ((3.5e39,),)"],
)
def test_tuple_numeric_literals_reject_out_of_range_values(parse, binding):
    ast = parse(f"fn main() -> None:\n    let {binding}\n")
    with pytest.raises(ExceptionGroup) as exc:
        SemanticAnalyzer(ast).analyze()
    assert any("out of range" in str(error) for error in exc.value.exceptions)


def test_none_producing_call_rejected_before_binding(parse):
    ast = parse("fn nothing() -> None:\n    return None\nfn main() -> None:\n    let (value) = nothing()\n")
    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize("binding", ["let (value, other) = (nothing(), 1)", "let (value, other) = (None, 1)"])
def test_none_tuple_element_binds_none(parse, binding):
    ast = parse(
        "fn nothing() -> None:\n    return None\nfn take(value: None) -> int32:\n    return 1\n"
        f"fn main() -> None:\n    {binding}\n    print(take(value) + other)\n"
    )
    SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize(
    ("pattern", "message"),
    [
        ("Point { x: first, x: second }", "appears more than once"),
        ("Point { x: first, missing: second }", "Unknown record field 'missing'"),
        ("Other { x: first }", "Record pattern does not match subject"),
        ("Point { x: first, y: existing }", "already declared in this scope"),
    ],
)
def test_invalid_record_pattern_publishes_no_type(parse, pattern, message):
    ast = parse(f"""record Point:
    x: int32
    y: int32
record Other:
    x: int32
fn main() -> None:
    let existing = 1
    let {pattern} = Point {{ x: 1, y: 2 }}
""")
    analyzer = SemanticAnalyzer(ast)
    with pytest.raises(ExceptionGroup) as exc:
        analyzer.analyze()
    assert any(message in str(error) for error in exc.value.exceptions)
    assert _bindings_without_type(analyzer, "first", "second")


@pytest.mark.parametrize(
    ("clause", "error"),
    [
        ("let (label, count) = resume 'a'\n            return (label, count)", None),
        ("let (label, count) = (resume 'a', resume 'b')\n            return label", None),
        ("let (label, count, extra) = resume 'a'\n            return (label, count)", "Tuple pattern does not match"),
    ],
)
def test_handler_clause_destructures_resumed_values(parse, clause, error):
    ast = parse(f"""effect Ask:
    fn text() -> string:
        ...
fn run() -> tuple[string, int32] & {{Ask}}:
    return (perform Ask.text(), 1)
fn main() -> None:
    let result = handle run():
        effect Ask.text():
            {clause}
""")
    if error is None:
        SemanticAnalyzer(ast).analyze()
        return
    with pytest.raises((ExceptionGroup, SemanticError)) as raised:
        SemanticAnalyzer(ast).analyze()
    assert error in str(raised.value) or any(error in str(item) for item in raised.value.exceptions)


# docs/examples/02-intermediate/18b-swap-objects.sl
NODE = "class Node:\n    pub n: int32 = 0\n    pub kids: list[Node] = []\nfn use(a: Node, b: Node) -> int32:\n"


@pytest.mark.parametrize(
    "body",
    [
        "    (a, b) := (b, a)\n    return a.n\n",
        "    let (x, (y, _)) = (a, (b, 1))\n    return x.n\n",
        "    let (x, ...rest) = (a, 1, 2)\n    return x.n\n",
        "    return match (a, 1):\n        (x, 2) => x.n\n        (_, _) => 1\n",
    ],
)
def test_a_tuple_literal_that_nothing_holds_can_have_a_recursive_object(parse, body: str) -> None:
    SemanticAnalyzer(parse(NODE + body)).analyze()


@pytest.mark.parametrize(
    "body",
    [
        "    let pair = (a, b)\n    return 1\n",
        "    let (x, ...rest) = (1, a)\n    return 1\n",
        "    let (pair, _) = ((a, 1), 1)\n    return 1\n",
        "    return match (a, 1):\n        (x, 2) => x.n\n        (_, _) as pair => 1\n",
    ],
)
def test_a_tuple_that_a_name_holds_cannot_have_a_recursive_object(parse, body: str) -> None:
    with pytest.raises(SemanticError, match="Recursive class field"):
        SemanticAnalyzer(parse(NODE + body)).analyze()
