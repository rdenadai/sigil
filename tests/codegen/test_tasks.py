"""Lowering shapes of async functions, await, spawn, cancel, and async entry points.

Coverage program: docs/examples/04-expert/21a-async-tasks.sl.
"""

import re

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.tasks import ASYNC_MAIN_ERRORS
from src.analyzer.types import NONE, ResultType
from src.codegen import CodeGenerator
from src.codegen.base import CodegenError
from src.lexer import Lexer
from src.parser import ASTType, Parser

SQUARE = "async fn square(value: int32) -> int32:\n    return value * value\n\n"


def generate(source: str, *, test_mode: bool = False) -> str:
    analysis = SemanticAnalyzer(Parser(Lexer("tasks.sl", source.splitlines()).tokenize()).parse()).analyze()
    return CodeGenerator(analysis, test_mode=test_mode).generate()


def function(ir_text: str, name: str) -> str:
    """Return the body of one LLVM function."""
    match = re.search(rf'^define [^@]*@"?{re.escape(name)}"?\(.*?^}}', ir_text, re.MULTILINE | re.DOTALL)
    assert match is not None, name
    return match.group(0)


def test_an_async_function_returns_a_cold_task_that_runs_its_body() -> None:
    ir_text = generate(SQUARE + "async fn main() -> None:\n    print(await square(3))\n")

    factory = function(ir_text, "sigil__square")
    assert factory.startswith("define i8* @")
    assert 'call i8* @"malloc"' in factory
    assert 'call i8* @"sigil_task_new"(i8* (i8*)* @' in factory
    assert 'define i32 @"sigil__square.async"(i8* %".1", i32 %".2")' in ir_text
    entry = function(ir_text, "sigil__square.async.task")
    assert 'call i32 @"sigil__square.async"' in entry
    assert 'call i8* @"malloc"' in entry
    assert 'call void @"free"' in function(ir_text, "sigil__square.async.task.frame.release")


def test_await_suspends_and_a_cancel_leaves_through_the_return_path() -> None:
    ir_text = generate(
        SQUARE
        + "async fn twice(value: int32) -> int32:\n"
        + "    let note: string = 'kept'\n"
        + "    let first = await square(value)\n"
        + "    return first + first\n\n"
        + "async fn main() -> None:\n    print(await twice(2))\n"
    )

    body = function(ir_text, "sigil__twice.async")
    assert 'call i8 @"sigil_task_await"(i8*' in body
    cancel = body[body.index("await_cancel:") : body.index("await_resume:")]
    # The cold Task made by the call is dropped, the local string released, and a zero result returned.
    assert 'call void @"sigil_task_release"' in cancel
    assert 'call void @"sigil_string_release"' in cancel
    assert "ret i32 0" in cancel


def test_awaiting_a_stored_task_keeps_its_own_reference() -> None:
    ir_text = generate(SQUARE + "async fn main() -> None:\n    let t = square(3)\n    print(await t)\n")

    body = function(ir_text, "sigil.main.async")
    assert body.index('call void @"sigil_task_retain"') < body.index('call i8 @"sigil_task_await"')


def test_await_in_a_try_finally_runs_the_finally_on_cancel() -> None:
    ir_text = generate(
        SQUARE
        + "async fn guarded() -> int32:\n"
        + "    try:\n        return await square(2)\n"
        + "    finally:\n        print('cleanup')\n\n"
        + "async fn main() -> None:\n    print(await guarded())\n"
    )

    body = function(ir_text, "sigil__guarded.async")
    cancel = body[body.index("await_cancel:") : body.index("await_resume:")]
    assert cancel.rstrip().endswith('br label %"try_return_finally"')


def test_spawn_and_cancel_call_the_executor() -> None:
    ir_text = generate(
        SQUARE + "async fn main() -> None:\n    let t = spawn(square(3))\n    cancel(t)\n    cancel(square(4))\n"
    )

    body = function(ir_text, "sigil.main.async")
    assert body.count('call void @"sigil_task_spawn"') == 1
    assert body.count('call void @"sigil_task_cancel"') == 2


def test_async_main_runs_its_body_as_the_root_task() -> None:
    ir_text = generate(SQUARE + "async fn main() -> int32:\n    return await square(2)\n")

    main = function(ir_text, "main")
    assert 'call i8* @"sigil_task_new"' in main
    assert 'call i8 @"sigil_task_run_main"' in main
    assert 'call void @"exit"(i32 1)' in main
    assert 'define i32 @"sigil.main.async"(i8*' in ir_text


def test_synchronous_programs_do_not_reference_the_executor() -> None:
    assert "sigil_task_" not in generate("fn main() -> None:\n    print(1)\n")


def test_a_handle_that_spawns_joins_its_scope() -> None:
    effect = (
        "effect Ask:\n    fn get() -> int32:\n        ...\n\n"
        "fn need() -> int32 & {Ask}:\n    return perform Ask.get()\n\n"
    )
    spawning = generate(
        effect
        + SQUARE
        + "async fn main() -> None:\n"
        + "    let r: int32 = handle need():\n"
        + "        effect Ask.get():\n"
        + "            let _ = spawn(square(2))\n"
        + "            return resume 1\n"
        + "    print(r)\n"
    )
    body = function(spawning, "sigil.main.async")
    assert body.index('call i8* @"sigil_task_scope_open"') < body.index('call i8 @"sigil_task_scope_close"')
    plain = generate(
        effect + "async fn main() -> None:\n    let r: int32 = handle need():\n"
        "        effect Ask.get() => resume 1\n    print(r)\n"
    )
    assert "sigil_task_scope_open" not in plain


def test_an_async_method_and_an_async_local_function_return_tasks() -> None:
    ir_text = generate(
        "class Box:\n    value: int32 = 0\n\n"
        "    fn new(value: int32) -> Box:\n        self.value := value\n        return self\n\n"
        "    async fn get(self) -> int32:\n        return self.value\n\n"
        "async fn main() -> None:\n"
        "    let base = 1\n"
        "    async fn add(x: int32) -> int32:\n        return x + base\n"
        "    print((await Box(2).get()) + (await add(3)))\n"
    )

    method = function(ir_text, "Box.get")
    assert method.startswith("define i8* @")
    assert 'call void @"sigil_class_retain"' in method
    assert 'define i32 @"Box.get.async"(%"sigil.class.Box"*' in ir_text
    assert 'call void @"sigil_closure_retain"' in function(ir_text, "local.0")


def test_an_async_test_runs_under_the_executor() -> None:
    ir_text = generate(SQUARE + "test 'awaits':\n    assert (await square(3)) == 9\n", test_mode=True)

    runner = function(ir_text, "sigil__test.0")
    assert 'call i8 @"sigil_task_run_main"' in runner
    assert 'define void @"sigil__test.0.async"(i8*' in ir_text


def test_task_values_in_collections_use_task_reference_counts() -> None:
    ir_text = generate(
        SQUARE
        + "async fn main() -> None:\n"
        + "    let tasks: list[Task[int32]] = [square(1), square(2)]\n"
        + "    for t in tasks:\n        print(await t)\n"
    )

    # The list holds its Tasks through the element type operations, which count Task references.
    assert 'call void @"sigil_task_retain"' in function(ir_text, ".sigil.typeops.Task[int32].retain")
    assert 'call void @"sigil_task_release"' in function(ir_text, ".sigil.typeops.Task[int32].release")


@pytest.mark.parametrize("error", ASYNC_MAIN_ERRORS, ids=str)
def test_async_main_cannot_return_std_io_errors_yet(error) -> None:
    # The analyzer accepts these only for the records std.io and std.net will export.
    source = "async fn main() -> Result[None, PipelineError]:\n    return Ok(None)\n"
    analysis = SemanticAnalyzer(Parser(Lexer("tasks.sl", source.splitlines()).tokenize()).parse()).analyze()
    main = next(node for node in analysis["body"] if node.type == ASTType.MAIN_DECLARATION)
    main.metadata["declared_return_type"] = ResultType(NONE, error)

    with pytest.raises(CodegenError, match="async main cannot return .* until std.io and std.net exist"):
        CodeGenerator(analysis).generate()
