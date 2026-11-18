"""Semantic coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError


@pytest.mark.parametrize("length", [3, 4])
def test_signature_ignores_unevaluated_comparison_operand(parse, length):
    ast = parse(f"""let source = 3
let (_, n) = (2 < 1 < (source := 4), source)
fn f(a: array[int32, n]) -> int32:
    return int32(a.len())
fn main() -> int32:
    return f(![{', '.join('1' for _ in range(length))}])
""")
    if length == 4:
        with pytest.raises((ExceptionGroup, SemanticError)):
            SemanticAnalyzer(ast).analyze()
    else:
        SemanticAnalyzer(ast).analyze()


def test_ternary_preserves_selected_branch_constant(parse):
    ast = parse("""let source = 3
let (_, size) = (true ? (source := 4) : (source := 5), source)
let items: array[int32, source] = ![1, 2, 3, 4]
fn main() -> int32:
    return size
""")
    SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize("length", [3, 4])
def test_signature_reflects_assignment_in_ordinary_initializer(parse, length):
    ast = parse(f"""let (n,) = (3,)
let ignored = (n := 4)
fn f(a: array[int32, n]) -> int32:
    return int32(a.len())
fn main() -> int32:
    return f(![{', '.join('1' for _ in range(length))}])
""")
    if length == 3:
        with pytest.raises((ExceptionGroup, SemanticError)):
            SemanticAnalyzer(ast).analyze()
    else:
        SemanticAnalyzer(ast).analyze()


def test_signature_snapshots_only_include_referenced_constants(parse):
    source = "".join(f"let value{index} = {index}\n" for index in range(32))
    source += "".join(f"fn f{index}() -> int32:\n    return 1\n" for index in range(32))
    analyzer = SemanticAnalyzer(parse(source))
    analyzer.analyze()
    assert all(not snapshot for _, snapshot in analyzer._signature_compile_time_values.values())


@pytest.mark.parametrize("length", [4, 5])
def test_destructured_constant_uses_selected_ternary_branch(parse, length):
    ast = parse(f"""let source = 3
let (_, size) = (true ? (source := 4) : (source := 5), source)
fn check(values: array[int32, size]) -> int32:
    return int32(values.len())
fn main() -> int32:
    return check(![{', '.join('1' for _ in range(length))}])
""")
    if length == 5:
        with pytest.raises((ExceptionGroup, SemanticError)):
            SemanticAnalyzer(ast).analyze()
    else:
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
    ast = parse(source + "fn length(values: array[int32, size]) -> int32:\n    return int32(values.len())\n"
                + after + "fn main() -> int32:\n    return length(![1])\n")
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


@pytest.mark.parametrize("length", [3, 4])
def test_destructured_signature_constant_follows_initializer_order(parse, length):
    ast = parse(f"""let source = 3
let (_, size) = (source := 4, source)
fn length(values: array[int32, size]) -> int32:
    return int32(values.len())
fn main() -> int32:
    return length(![{", ".join("1" for _ in range(length))}])
""")
    if length == 3:
        with pytest.raises(ExceptionGroup):
            SemanticAnalyzer(ast).analyze()
    else:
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


def test_class_pattern_is_rejected(parse):
    ast = parse("""class Point:
    x: int32 = 1
fn main() -> None:
    let Point { x } = Point()
""")
    with pytest.raises((ExceptionGroup, SemanticError)) as error:
        SemanticAnalyzer(ast).analyze()
    assert "Record pattern does not match subject" in str(error.value)


@pytest.mark.parametrize(
    "source",
    [
        "fn main() -> None:\n    let (a, b, ...rest) = (1,)\n",
        "fn unpack(values: tuple[int32, ...]) -> None:\n    let (a, ...rest) = values\n    return None\n",
    ],
)
def test_invalid_rest_subject_is_rejected(parse, source):
    with pytest.raises((ExceptionGroup, SemanticError)) as error:
        SemanticAnalyzer(parse(source)).analyze()
    assert "Tuple pattern does not match subject tuple" in str(error.value)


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


def test_invalid_initializer_does_not_publish_bindings(parse):
    ast = parse("""fn main() -> None:
    let (good, bad) = (1, missing)
    print(good)
""")
    analyzer = SemanticAnalyzer(ast)
    with pytest.raises(ExceptionGroup) as exc:
        analyzer.analyze()
    messages = [str(error) for error in exc.value.exceptions]
    assert any("Undefined variable 'missing'" in message for message in messages)
    assert any("Undefined variable 'good'" in message for message in messages)
    assert all(not scope.contains_local("good") and not scope.contains_local("bad") for scope in analyzer.scopes)


def test_duplicate_nested_binding_does_not_publish_any_name(parse):
    ast = parse("""fn main() -> None:
    let (first, (other, first)) = (1, (2, 3))
""")
    analyzer = SemanticAnalyzer(ast)
    with pytest.raises(ExceptionGroup) as exc:
        analyzer.analyze()
    assert any("bound more than once" in str(error) for error in exc.value.exceptions)
    assert all(not scope.contains_local("first") and not scope.contains_local("other") for scope in analyzer.scopes)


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


@pytest.mark.parametrize("value", ["2147483648", "3.5e39"])
def test_grouped_numeric_literals_reject_out_of_range_values(parse, value):
    ast = parse(f"fn main() -> None:\n    let (value) = {value}\n")
    with pytest.raises(ExceptionGroup) as exc:
        SemanticAnalyzer(ast).analyze()
    assert any("out of range" in str(error) for error in exc.value.exceptions)


@pytest.mark.parametrize(
    "binding", ["(value,) = (2147483648,)", "(...value,) = (2147483648,)", "((value,),) = ((3.5e39,),)"]
)
def test_tuple_numeric_literals_reject_out_of_range_values(parse, binding):
    ast = parse(f"fn main() -> None:\n    let {binding}\n")
    with pytest.raises(ExceptionGroup) as exc:
        SemanticAnalyzer(ast).analyze()
    assert any("out of range" in str(error) for error in exc.value.exceptions)


@pytest.mark.parametrize(
    "binding", ["let (value) = nothing()", "let (value, other) = (nothing(), 1)", "let (value, other) = (None, 1)"]
)
def test_none_producing_call_rejected_before_binding(parse, binding):
    ast = parse(f"fn nothing() -> None:\n    return None\nfn main() -> None:\n    {binding}\n")
    with pytest.raises(ExceptionGroup):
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
def test_invalid_record_pattern_does_not_publish_bindings(parse, pattern, message):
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
    assert all(not scope.contains_local("first") and not scope.contains_local("second") for scope in analyzer.scopes)
