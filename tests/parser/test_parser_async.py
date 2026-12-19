"""Parser contracts for async functions, await, and Task types.

Coverage program: docs/examples/04-expert/21a-async-tasks.sl.
"""

from collections.abc import Callable
from typing import Any

import pytest

from conftest import find_all, find_first
from src.parser import ASTType

Parse = Callable[[str], dict[str, Any]]


def _shape(node: Any) -> Any:
    """Return the nesting of node types below a node, ignoring values."""
    return (str(node.type), tuple(_shape(child) for child in node.children))


def test_async_functions_and_await(parse: Parse) -> None:
    ast = parse(
        "async fn fetch_user(id: int32) -> string:\n"
        "    return await fetch(id)\n\n"
        "async fn main() -> None:\n"
        "    print(await fetch_user(1))\n"
    )
    assert [node.value.is_async for node in ast["body"]] == [True, True]
    assert ast["body"][1].type == ASTType.MAIN_DECLARATION
    awaits = find_all(ast, "AwaitExpression")
    assert [node.children[0].value for node in awaits] == ["fetch", "fetch_user"]


def test_plain_function_is_not_async(parse: Parse) -> None:
    ast = parse("fn f() -> int32:\n    return 1\n")
    assert ast["body"][0].value.is_async is False


def test_async_local_exported_and_decorated_functions(parse: Parse) -> None:
    ast = parse(
        "export async fn shared() -> int32:\n"
        "    return 1\n\n"
        "@trace\n"
        "async fn traced() -> int32:\n"
        "    async fn inner() -> int32:\n"
        "        return 2\n"
        "    return await inner()\n"
    )
    declarations = find_all(ast, ASTType.FUNCTION_DECLARATION)
    assert [(node.value.name, node.value.is_async) for node in declarations] == [
        ("shared", True),
        ("traced", True),
        ("inner", True),
    ]


def test_async_methods_and_protocol_requirements(parse: Parse) -> None:
    ast = parse(
        "class Client:\n"
        "    async fn get(self) -> int32:\n"
        "        return 1\n"
        "    override async fn put(self) -> None:\n"
        "        return\n\n"
        "protocol Source:\n"
        "    async fn read(self) -> int32\n"
        "    fn close(self) -> Task[None]\n"
    )
    methods = find_all(ast, ASTType.CLASS_METHOD)
    assert [(node.value.fn.name, node.value.fn.is_async, node.value.is_override) for node in methods] == [
        ("get", True, False),
        ("put", True, True),
    ]
    requirements = find_all(ast, ASTType.PROTOCOL_METHOD)
    assert [(node.value.fn.name, node.value.fn.is_async) for node in requirements] == [
        ("read", True),
        ("close", False),
    ]


@pytest.mark.parametrize(
    ("awaited", "tried"),
    [
        ("await t + 1", "try t + 1"),
        ("a + await t", "a + try t"),
        ("await f(x).value", "try f(x).value"),
        ("await t ? 1 : 0", "try t ? 1 : 0"),
        ("(await t) + 1", "(try t) + 1"),
    ],
)
def test_await_binds_exactly_like_try(parse: Parse, awaited: str, tried: str) -> None:
    await_ast = parse(f"let value = {awaited}\n")["body"][0]
    try_ast = parse(f"let value = {tried}\n")["body"][0]
    assert str(_shape(await_ast)).replace("AwaitExpression", "TryExpression") == str(_shape(try_ast))


def test_try_await_nests_await_inside_try(parse: Parse) -> None:
    node = find_first(parse("async fn f() -> None:\n    try await t\n"), ASTType.TRY_EXPRESSION)
    assert node is not None
    assert node.children[0].type == ASTType.AWAIT_EXPRESSION


def test_await_requires_an_operand(parse: Parse) -> None:
    with pytest.raises(ExceptionGroup):
        parse("async fn f() -> None:\n    await\n")


def test_async_lambda_is_a_syntax_error(parse: Parse) -> None:
    with pytest.raises(ExceptionGroup) as errors:
        parse("let f = async lambda => 1\n")
    assert "Async lambdas are not supported" in str(errors.value.exceptions[0])


def test_async_must_precede_fn(parse: Parse) -> None:
    with pytest.raises(ExceptionGroup):
        parse("async let x = 1\n")


def test_task_types_keep_their_effect_clause(parse: Parse) -> None:
    ast = parse(
        "let t: Task[int32] & {IO} = make()\n"
        "fn factory() -> (Task[int32] & {IO}):\n"
        "    return make()\n"
        "async fn effectful() -> int32 & {IO}:\n"
        "    return 1\n"
    )
    annotation = ast["body"][0].value.declared_type
    assert annotation.value == "Task"
    assert annotation.metadata["effects"] == ("IO",)
    factory = ast["body"][1].value
    assert factory.return_type_node.metadata["effects"] == ("IO",)
    assert factory.effects == ()
    assert ast["body"][2].value.effects == ("IO",)


def test_unparenthesized_task_effects_belong_to_the_function(parse: Parse) -> None:
    function = parse("fn make() -> Task[int32] & {IO}:\n    return start()\n")["body"][0].value
    assert function.return_type_node.metadata.get("effects", ()) == ()
    assert function.effects == ("IO",)
