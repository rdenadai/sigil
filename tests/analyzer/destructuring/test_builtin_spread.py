"""Builtin spread coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from src.analyzer import SemanticAnalyzer


@pytest.mark.parametrize("arguments", ["1", "observe()", "value=observe()"])
def test_input_rejects_direct_arguments(parse, arguments):
    ast = parse(f"""fn observe() -> int32:
    print('side effect')
    return 1
fn main() -> None:
    input({arguments})
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("input expects 0 arguments" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("arguments", ["...(1,)", "...(), 1", "...(), ...(1,)"])
def test_input_spread_rejects_nonzero_argument_count(parse, arguments):
    ast = parse(f"fn main() -> None:\n    input({arguments})\n")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("input expects 0 arguments" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("arguments", ["...(), ...()", "...(), 1, 2", "...(1, 2), ...()"])
def test_print_spread_rejects_wrong_argument_count(parse, arguments):
    ast = parse(f"fn main() -> None:\n    print({arguments})\n")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("print expects 1 argument(s)" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("argument", ["value", "...(value,)", "...(), ...(value,)", "...(), value"])
@pytest.mark.parametrize(
    ("value", "expected_type"),
    [
        (": Option[Callable[int32, int32]] = None", "Option[callable]"),
        (": list[Iterator[int32]] = []", "list[Iterator[int32]]"),
        (" = iter(range(1, 3))", "Iterator[int32]"),
        (": map[string, Iterator[int32]] = {}", "map[string, Iterator[int32]]"),
        (" = range(1, 3)", "range[int32]"),
        (" = (1, range(1, 3))", "tuple[int32, range[int32]]"),
    ],
)
def test_print_rejects_concrete_unsupported_types(parse, argument, value, expected_type):
    ast = parse(f"""fn main() -> None:
    let value{value}
    print({argument})
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any(
        f"print does not support argument type '{expected_type}'" in str(item) for item in error.value.exceptions
    )


def test_print_rejects_unsupported_result_of_expression_containing_junction(parse):
    ast = parse("fn main() -> None:\n    print([any([1], [2])])\n")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any(
        "print does not support argument type 'list[any[list[int32], list[int32]]]'" in str(item) for item in error.value.exceptions
    )


@pytest.mark.parametrize("name", ["len", "abs", "iter", "next", "to_list", "Ok", "Err"])
@pytest.mark.parametrize("arguments", ["...(), ...()", "...(), 1, 2"])
def test_unary_builtin_spread_rejects_wrong_argument_count(parse, name, arguments):
    ast = parse(f"fn main() -> None:\n    {name}({arguments})\n")
    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(ast).analyze()


def test_range_spread_uses_step_snapshot_before_later_side_effect(parse):
    ast = parse("""fn main() -> None:
    let step = 1
    let values = range(...(0, 9, step), ...(((step := 0) == 0) ? () : ()))
""")
    SemanticAnalyzer(ast).analyze()


def test_range_spread_rejects_zero_step_before_later_side_effect(parse):
    ast = parse("""fn main() -> None:
    let step = 0
    let values = range(...(0, 9, step), ...(((step := 1) == 0) ? () : ()))
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("range step cannot be zero" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(
    "name,initial,later,valid",
    [
        ("range", 1, 0, True),
        ("range", 0, 1, False),
        ("take", 1, -1, True),
        ("take", -1, 1, False),
        ("skip", 1, -1, True),
        ("skip", -1, 1, False),
    ],
)
def test_builtin_positional_snapshot_precedes_spread_side_effect(parse, name, initial, later, valid):
    arguments = "0, 9, value" if name == "range" else "[1, 2], value"
    ast = parse(f"""fn main() -> None:
    let value = {initial}
    let result = {name}({arguments}, ...(((value := {later}) == 0) ? () : ()))
""")
    if valid:
        SemanticAnalyzer(ast).analyze()
    else:
        with pytest.raises(ExceptionGroup):
            SemanticAnalyzer(ast).analyze()


@pytest.mark.parametrize("name", ["take", "skip"])
def test_adapter_rejects_negative_count_from_tuple_spread(parse, name):
    ast = parse(f"fn main() -> None:\n    let values = {name}(...([1, 2], -1))\n")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("count cannot be negative" in str(item) for item in error.value.exceptions)


def test_range_spread_rejects_constant_zero_step(parse):
    ast = parse("fn main() -> None:\n    let numbers = range(...(1, 4, 0))\n")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert any("range step cannot be zero" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("values", ["()", "(1, 2, 3, 4)", "(1, 'x')"])
def test_range_spread_rejects_invalid_arguments(parse, values):
    ast = parse(f"fn main() -> None:\n    let numbers = range(...{values})\n")
    with pytest.raises(ExceptionGroup):
        SemanticAnalyzer(ast).analyze()
