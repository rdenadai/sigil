"""Captured bindings; coverage program: docs/examples/01-basics/07c-local-functions-captures-and-generics.sl."""

import pytest

from src.analyzer import SemanticAnalyzer


@pytest.mark.parametrize("statement", ["a := b", "a += 1", "(a, b) := (b, a)"])
def test_local_function_cannot_assign_to_captured_variable(parse, statement) -> None:
    ast = parse(f"""fn main() -> None:
    let a = 1
    let b = 2
    fn change() -> None:
        if b == 2:
            {statement}
        return None
    change()
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert [item.message for item in error.value.exceptions] == ["Cannot assign to captured variable 'a'"]


@pytest.mark.parametrize(
    ("value", "statement"),
    [
        ("0", "(captured,) := (7,)"),
        ("(0,)", "(...captured,) := (7,)"),
        ("Box { value: 0 }", "Box { ...captured: Box } := Box { value: 7 }"),
    ],
)
def test_local_function_cannot_destructure_into_write_only_capture(parse, value, statement) -> None:
    ast = parse(f"""record Box:
    value: int32
fn main() -> None:
    let captured = {value}
    fn update() -> None:
        {statement}
        return None
    update()
""")
    with pytest.raises(ExceptionGroup) as error:
        SemanticAnalyzer(ast).analyze()
    assert [item.message for item in error.value.exceptions] == ["Cannot assign to captured variable 'captured'"]


def test_module_parameter_and_shadowing_bindings_stay_assignable(parse) -> None:
    ast = parse("""let total = 1
let other = 2
fn bump(step: int32) -> None:
    total := total + step
    (total, other) := (other, total)
    step := 0
    fn inner(value: int32) -> None:
        let step = value
        (step, value) := (value, step)
        return None
    inner(step)
    return None
fn main() -> None:
    let a = 1
    for i in 0..2:
        (a, i) := (i, a)
    bump(a)
""")
    SemanticAnalyzer(ast).analyze()
