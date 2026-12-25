"""Semantic rules for async functions, await, spawn, cancel, and Task values.

Coverage program: docs/examples/04-expert/21a-async-tasks.sl.
"""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.core_protocols import ERROR, PIPELINE_ERROR
from src.analyzer.schema import SemanticError
from src.analyzer.symbols import FunctionSymbol, qualified_codegen_name
from src.analyzer.tasks import ASYNC_MAIN_ERRORS
from src.analyzer.types import INT32, NONE, RecordType, ResultType, TaskType
from src.lexer import Lexer
from src.parser import ASTType, Parser

PRELUDE = "async fn fetch(id: int32) -> int32:\n    return id\n\n"


def analyze(source: str):
    ast = Parser(Lexer("async.sl", source.splitlines()).tokenize()).parse()
    return SemanticAnalyzer(ast).analyze()


def errors(source: str) -> list[SemanticError]:
    try:
        analyze(source)
    except ExceptionGroup as group:
        return list(group.exceptions)
    except SemanticError as error:
        # Signature errors stop analysis before the body pass.
        return [error]
    return []


def messages(source: str) -> list[str]:
    return [error.message for error in errors(source)]


def test_async_call_produces_a_cold_task() -> None:
    analysis = analyze(PRELUDE + "async fn main() -> None:\n    let t = fetch(1)\n    let v: int32 = await t\n")
    fetch = analysis["symbols"]["fetch"]
    assert isinstance(fetch, FunctionSymbol)
    assert fetch.type.returns == TaskType(INT32)
    assert analysis["uses_async"] is True


def test_programs_without_async_do_not_use_async() -> None:
    assert analyze("fn main() -> None:\n    print(1)\n")["uses_async"] is False


def test_async_fn_and_task_factory_have_the_same_type() -> None:
    analysis = analyze(
        PRELUDE
        + "fn later(id: int32) -> Task[int32]:\n    return fetch(id)\n\n"
        + "async fn main() -> None:\n"
        + "    let f: Callable[int32, Task[int32]] = fetch\n"
        + "    let g: Callable[int32, Task[int32]] = later\n"
        + "    print((await f(1)) + (await g(2)))\n"
    )
    assert analysis["symbols"]["fetch"].type == analysis["symbols"]["later"].type.__class__(
        "fetch", (INT32,), TaskType(INT32), ("id",), (None,)
    )


def test_async_body_returns_the_result_type_not_the_task() -> None:
    assert "Cannot return Task[int32] from function returning int32" in messages(
        PRELUDE + "async fn wrong() -> int32:\n    return fetch(1)\n"
    )


def test_await_yields_the_task_result() -> None:
    assert messages(PRELUDE + "async fn main() -> None:\n    let s: string = await fetch(1)\n")


def test_await_requires_a_task() -> None:
    assert "await expects a Task, got int32" in messages("async fn main() -> None:\n    let v = await 1\n")


@pytest.mark.parametrize(
    "call",
    [
        "fetch(any(1, 2))",
        "any(1, 2) |> fetch",
        "Client().read(any(1, 2))",
        "Client.load(any(1, 2))",
        "any(Client(), Client()).read(1)",
        "any(any(Client()), any(Client())).read(1)",
        "any(fetch, fetch)(1)",
        "started(any(1, 2))",
    ],
)
@pytest.mark.parametrize("form", ["{}", "await ({})", "spawn({})"])
def test_a_junction_cannot_start_one_task_for_each_member(call: str, form: str) -> None:
    source = """class Client:
    async fn read(self, id: int32) -> int32:
        return await fetch(id)
    static async fn load(id: int32) -> int32:
        return await fetch(id)

"""
    source += "async fn main() -> None:\n    let started = lambda id: int32 -> Task[int32] => fetch(id)\n"
    if call.startswith("any(fetch"):
        source += "    let both = any(fetch, fetch)\n"
        call = "both(1)"
    source += f"    let x = {form.format(call)}\n"
    [error] = errors(PRELUDE + source)
    assert "The call would start one Task for each member of the junction" in error.message
    assert error.code == "E0382"
    assert error.help == "Keep the values in a list, and loop over it with one Task for each value"


@pytest.mark.parametrize(
    ("literal", "held"),
    [
        ("any(fetch(1), fetch(2))", "Task[int32]"),
        ("any(1, all(fetch(1)))", "Task[int32]"),
        ("any((fetch(1), 1))", "tuple[Task[int32], int32]"),
        ("all([fetch(1)])", "list[Task[int32]]"),
        ("any(maybe, None)", "Option[Task[int32]]"),
    ],
)
def test_a_junction_cannot_hold_a_task(literal: str, held: str) -> None:
    source = "async fn main() -> None:\n    let maybe: Option[Task[int32]] = fetch(3)\n"
    [error] = errors(PRELUDE + source + f"    let x = {literal}\n")
    assert f"A junction cannot hold '{held}', because nothing can await a Task inside it" in error.message
    assert error.code == "E0382"
    assert error.help == "Keep the values in a list, and loop over it with one Task for each value"


def test_a_junction_can_hold_async_functions() -> None:
    assert not errors(PRELUDE + "async fn main() -> None:\n    let both = any(fetch, fetch)\n")


def test_an_async_function_can_take_a_whole_junction() -> None:
    source = "async fn count(ids: any[int32]) -> int32:\n    return 2\n\n"
    source += "async fn main() -> None:\n    print(await count(any(1, 2)))\n"
    assert not errors(PRELUDE + source)


def test_await_binds_like_try() -> None:
    assert "Cannot perform operation '+' between Task[int32] and int32" in messages(
        PRELUDE + "async fn main() -> None:\n    print(await fetch(1) + 1)\n"
    )
    assert messages(PRELUDE + "async fn main() -> None:\n    print((await fetch(1)) + 1)\n") == []


def test_try_await_propagates_a_task_result() -> None:
    source = (
        "async fn parse() -> Result[int32, PipelineError]:\n    return Ok(1)\n\n"
        "async fn main() -> Result[None, PipelineError]:\n    let v: int32 = try await parse()\n    return Ok(None)\n"
    )
    assert messages(source) == []


@pytest.mark.parametrize(
    "body",
    [
        "fn main() -> None:\n    let v = await fetch(1)\n",
        "fn helper() -> int32:\n    return await fetch(1)\n",
        "async fn main() -> None:\n    let f = lambda => await fetch(1)\n",
        "async fn main() -> None:\n    fn inner() -> int32:\n        return await fetch(1)\n    print(1)\n",
    ],
)
def test_await_only_inside_async_fn(body: str) -> None:
    assert "await is only valid inside async fn" in messages(PRELUDE + body)


def test_await_is_rejected_in_finally() -> None:
    source = PRELUDE + (
        "async fn main() -> None:\n    try:\n        print(1)\n    finally:\n        let v = await fetch(1)\n"
    )
    assert "await is not allowed inside finally" in messages(source)


def test_local_async_fn_may_await() -> None:
    source = PRELUDE + (
        "async fn main() -> None:\n"
        "    async fn inner() -> int32:\n        return await fetch(1)\n"
        "    print(await inner())\n"
    )
    assert messages(source) == []


def test_spawn_returns_the_same_task_and_cancel_returns_none() -> None:
    analysis = analyze(
        PRELUDE + "async fn main() -> None:\n    let t = spawn(fetch(1))\n    let done = cancel(t)\n    cancel(t)\n"
    )
    calls = [node for node in analysis["body"][1].children if node.type == ASTType.VARIABLE_DECLARATION]
    types = analysis["node_types"]
    assert [types[id(call.children[0])] for call in calls] == [TaskType(INT32), NONE]


@pytest.mark.parametrize(
    "body",
    [
        "fn main() -> None:\n    let t = spawn(fetch(1))\n",
        "async fn main() -> None:\n    fn helper() -> Task[int32]:\n        return spawn(fetch(1))\n    print(1)\n",
        "async fn main() -> None:\n    let f = lambda => spawn(fetch(1))\n",
    ],
)
def test_spawn_only_lexically_inside_async_fn(body: str) -> None:
    assert "spawn is only valid inside async fn" in messages(PRELUDE + body)


ASK = (
    "effect Ask:\n    fn get() -> int32:\n        ...\n\nfn need() -> int32 & {Ask}:\n    return perform Ask.get()\n\n"
)


def test_await_is_rejected_inside_a_handle_expression() -> None:
    source = (
        ASK
        + PRELUDE
        + "async fn main() -> None:\n"
        + "    let t = spawn(fetch(1))\n"
        + "    let a: int32 = handle need() + (await t):\n"
        + "        effect Ask.get() => resume 1\n"
        + "    let b: int32 = handle need():\n"
        + "        effect Ask.get() => resume await t\n"
        + "    print(a + b)\n"
    )
    assert messages(source).count("await is not allowed inside a handle expression") == 2


def test_await_is_allowed_around_a_handle_and_in_functions_it_declares() -> None:
    source = (
        ASK
        + PRELUDE
        + "async fn main() -> None:\n"
        + "    let v = await fetch(1)\n"
        + "    let a: int32 = handle need():\n"
        + "        effect Ask.get():\n"
        + "            async fn later() -> int32:\n"
        + "                return await fetch(2)\n"
        + "            let _ = spawn(later())\n"
        + "            return resume v\n"
        + "    print(a + await fetch(3))\n"
    )
    assert messages(source) == []


def test_spawn_is_allowed_in_finally_and_cancel_anywhere() -> None:
    source = PRELUDE + (
        "fn stop(t: Task[int32]) -> None:\n    cancel(t)\n\n"
        "async fn main() -> None:\n"
        "    let t = fetch(1)\n"
        "    try:\n        print(1)\n    finally:\n        spawn(fetch(2))\n        stop(t)\n"
    )
    assert messages(source) == []


@pytest.mark.parametrize(
    ("call", "message"),
    [
        ("spawn(1)", "spawn expects a Task, got int32"),
        ("cancel('x')", "cancel expects a Task, got string"),
        ("spawn(fetch(1), fetch(2))", "spawn expects one positional Task argument"),
        ("cancel()", "cancel expects one positional Task argument"),
    ],
)
def test_spawn_and_cancel_check_their_argument(call: str, message: str) -> None:
    assert message in messages(PRELUDE + f"async fn main() -> None:\n    let x = {call}\n")


def test_user_functions_may_shadow_spawn() -> None:
    assert (
        messages("fn spawn(value: int32) -> int32:\n    return value\n\nfn main() -> None:\n    print(spawn(1))\n")
        == []
    )


@pytest.mark.parametrize(
    "statement",
    ["fetch(1)", "Client().get()", "later()", "pick(true) ? fetch(1) : fetch(2)", "1 |> fetch"],
)
def test_discarded_cold_task_is_an_error(statement: str) -> None:
    source = PRELUDE + (
        "class Client:\n    async fn get(self) -> int32:\n        return 1\n\n"
        "fn later() -> Task[int32]:\n    return fetch(1)\n\n"
        "fn pick(flag: bool) -> bool:\n    return flag\n\n"
        f"async fn main() -> None:\n    {statement}\n"
    )
    found = [error for error in errors(source) if error.code == "E0309"]
    assert [error.message for error in found] == ["Task is discarded without running"]


@pytest.mark.parametrize(
    "statement",
    ["let _ = fetch(1)", "spawn(fetch(1))", "await fetch(1)", "let t = fetch(1)"],
)
def test_task_statements_that_are_not_discards(statement: str) -> None:
    assert messages(PRELUDE + f"async fn main() -> None:\n    {statement}\n") == []


def test_discarded_task_in_nested_blocks_and_sync_code() -> None:
    source = PRELUDE + (
        "effect Log:\n    fn write(text: string) -> None:\n        ...\n\n"
        "fn emit() -> None & {Log}:\n    perform Log.write('x')\n\n"
        "fetch(0)\n\n"
        "fn main() -> None:\n"
        "    if true:\n        fetch(1)\n    else:\n        fetch(2)\n"
        "    for i in range(2):\n        fetch(i)\n"
        "    loop false:\n        fetch(3)\n"
        "    match 1:\n        1 => fetch(4)\n        _ => print(0)\n"
        "    try:\n        fetch(5)\n    finally:\n        fetch(6)\n"
        "    handle emit():\n        effect Log.write(text):\n            fetch(7)\n            resume None\n"
    )
    discarded = [error.line for error in errors(source) if error.code == "E0309"]
    assert discarded == [11, 15, 17, 19, 21, 23, 26, 28, 31]


def test_match_expression_arms_are_values() -> None:
    source = PRELUDE + "async fn main() -> None:\n    let t = match 1:\n        1 => fetch(1)\n        _ => fetch(2)\n"
    assert messages(source) == []


def test_tasks_can_be_stored_passed_and_captured() -> None:
    source = PRELUDE + (
        "fn first(tasks: list[Task[int32]]) -> Option[Task[int32]]:\n    return None\n\n"
        "async fn main() -> None:\n"
        "    let tasks: list[Task[int32]] = [fetch(1), fetch(2)]\n"
        "    let pair: tuple[Task[int32], int32] = (fetch(3), 3)\n"
        "    let t = fetch(4)\n"
        "    fn keep() -> Task[int32]:\n        return t\n"
        "    for task in tasks:\n        print(await task)\n"
        "    print(await keep())\n"
    )
    assert messages(source) == []


@pytest.mark.parametrize(
    "body",
    [
        "    print(t == t)\n",
        "    print(t)\n",
        "    print(`{t}`)\n",
        "    let m: map[Task[int32], int32] = {}\n",
        "    let s: set[Task[int32]] = {t}\n",
        "    let same = [t] == [t]\n",
    ],
)
def test_task_values_have_no_equality_print_or_hash(body: str) -> None:
    assert errors(PRELUDE + "async fn main() -> None:\n    let t = fetch(1)\n" + body)


def test_task_type_requires_one_argument() -> None:
    assert "Task requires a result type: Task[T]" in messages("fn f(t: Task) -> None:\n    return\n")
    assert "Task expects 1 type argument, got 2" in messages("fn f(t: Task[int32, string]) -> None:\n    return\n")


def test_effects_on_async_fn_and_task_types_are_rejected() -> None:
    effect = "effect Log:\n    fn write(text: string) -> None:\n        ...\n\n"
    assert "async functions cannot declare effects" in messages(
        effect + "async fn f() -> None & {Log}:\n    perform Log.write('x')\n"
    )
    assert "Task types cannot carry effects" in messages(effect + "fn f(t: Task[int32] & {Log}) -> None:\n    return\n")
    assert "async functions cannot declare effects" in messages("async fn f() -> None & {Blocking}:\n    return\n")


def test_effects_handled_inside_an_async_body_are_allowed() -> None:
    source = (
        "effect Log:\n    fn write(text: string) -> None:\n        ...\n\n"
        "fn emit() -> None & {Log}:\n    perform Log.write('x')\n\n"
        "async fn f() -> None:\n"
        "    handle emit():\n        effect Log.write(text) => resume None\n"
    )
    assert messages(source) == []
    unhandled = "effect Log:\n    fn write(text: string) -> None:\n        ...\n\nasync fn f() -> None:\n    perform Log.write('x')\n"
    assert "Unhandled effect 'Log'" in messages(unhandled)


def test_sync_factory_effects_belong_to_the_factory() -> None:
    source = PRELUDE + (
        "effect Log:\n    fn write(text: string) -> None:\n        ...\n\n"
        "fn make() -> Task[int32] & {Log}:\n    perform Log.write('x')\n    return fetch(1)\n"
    )
    assert messages(source) == []


@pytest.mark.parametrize(
    "body",
    [
        "    let name = input()\n",
        "    let name = ask()\n",
        "    let reader: Callable[string] & {Blocking} = ask\n    let name = reader()\n",
        "    let t = slow()\n",
    ],
)
def test_blocking_is_rejected_in_async_code(body: str) -> None:
    source = (
        "fn ask() -> string:\n    return input()\n\n"
        "async fn work(name: string = input()) -> None:\n    return\n\n"
        "fn slow() -> Task[None]:\n    let name = input()\n    return work(name)\n\n"
        "async fn main() -> None:\n" + body
    )
    assert "Blocking call in async fn would stop every Task" in messages(source)


def test_blocking_omitted_default_of_an_async_fn_is_checked_at_the_call() -> None:
    source = (
        "async fn work(name: string = input()) -> None:\n    return\n\nasync fn main() -> None:\n    await work()\n"
    )
    assert "Blocking call in async fn would stop every Task" in messages(source)
    supplied = source.replace("await work()", "await work('x')")
    assert messages(supplied) == []


def test_sync_helpers_inside_async_fn_may_block_until_called() -> None:
    source = (
        "async fn main() -> None:\n"
        "    fn ask() -> string:\n        return input()\n"
        "    let reader = lambda => input()\n"
        "    print('declared only')\n"
    )
    assert messages(source) == []


def test_blocking_stays_allowed_in_sync_main() -> None:
    assert messages("fn main() -> None:\n    print(input())\n") == []


@pytest.mark.parametrize("returns", ["None", "int32", "Result[None, PipelineError]"])
def test_async_main_return_types(returns: str) -> None:
    body = {"None": "    print(1)\n", "int32": "    return 0\n", "Result[None, PipelineError]": "    return Ok(None)\n"}
    assert messages(f"async fn main() -> {returns}:\n" + body[returns]) == []


def test_async_main_rejects_other_return_types() -> None:
    assert (
        "async main must return None, int32, Result[None, PipelineError], Result[None, IoError], "
        "Result[None, NetError], Result[None, ProcessError], "
        "Result[None, SharedError], Result[None, WorkerError], Result[None, MatrixError], "
        "Result[None, RandomError], or Result[None, Error]" in messages("async fn main() -> string:\n    return 'x'\n")
    )


def test_async_main_error_types_match_std_module_identity() -> None:
    io_error = RecordType(qualified_codegen_name("std.files.io", "IoError"))
    net_error = RecordType(qualified_codegen_name("std.network.net", "NetError"))
    process_error = RecordType(qualified_codegen_name("std.system.process", "ProcessError"))
    shared_error = RecordType(qualified_codegen_name("std.system.shared", "SharedError"))
    worker_error = RecordType(qualified_codegen_name("std.concurrent.worker", "WorkerError"))
    matrix_error = RecordType(qualified_codegen_name("std.numbers.matrix", "MatrixError"))
    random_error = RecordType(qualified_codegen_name("std.numbers.random", "RandomError"))
    records = (io_error, net_error, process_error, shared_error, worker_error, matrix_error, random_error)
    assert ASYNC_MAIN_ERRORS == (PIPELINE_ERROR, *records, ERROR)
    local = "record IoError:\n    code: string\n    message: string\n\nasync fn main() -> Result[None, IoError]:\n"
    assert "async main must return" in " ".join(messages(local + "    return Ok(None)\n"))
    assert ResultType(NONE, io_error).error != RecordType("IoError")


def test_async_methods_override_and_witness_task_factories() -> None:
    source = PRELUDE + (
        "class Base:\n    fn get(self) -> Task[int32]:\n        return fetch(1)\n\n"
        "class Derived(Base):\n    override async fn get(self) -> int32:\n        return 2\n\n"
        "class Other(Derived):\n    override fn get(self) -> Task[int32]:\n        return fetch(3)\n\n"
        "protocol Source:\n    async fn read(self) -> int32\n\n"
        "class File:\n    fn read(self) -> Task[int32]:\n        return fetch(4)\n\n"
        "class Socket:\n    async fn read(self) -> int32:\n        return 5\n\n"
        "async fn total(source: Source) -> int32:\n    return await source.read()\n\n"
        "async fn main() -> None:\n    print(await total(File()))\n    print(await total(Socket()))\n"
    )
    assert messages(source) == []


def test_async_override_must_keep_the_result_type() -> None:
    source = PRELUDE + (
        "class Base:\n    fn get(self) -> Task[int32]:\n        return fetch(1)\n\n"
        "class Derived(Base):\n    override async fn get(self) -> string:\n        return 'x'\n"
    )
    assert messages(source)


def test_async_constructor_is_rejected() -> None:
    assert "Constructor 'new' cannot be async" in messages(
        "class Box:\n    value: int32\n    async fn new(self, value: int32) -> Self:\n        self.value = value\n"
    )


def test_decorators_wrap_async_functions() -> None:
    source = (
        "fn trace(f: Callable[int32, Task[int32]]) -> Callable[int32, Task[int32]]:\n    return f\n\n"
        "@trace\nasync fn fetch(id: int32) -> int32:\n    return id\n\n"
        "async fn main() -> None:\n    print(await fetch(1))\n"
    )
    assert messages(source) == []


def test_async_test_blocks_are_recorded() -> None:
    analysis = analyze(
        PRELUDE + "test 'awaits':\n    assert_eq(await fetch(1), 1)\n\ntest 'plain':\n    assert_eq(1, 1)\n"
    )
    tests = [node for node in analysis["body"] if node.type == ASTType.TEST_DECLARATION]
    assert [node.children[0].value.is_async for node in tests] == [True, False]


def test_generic_async_functions_infer_through_tasks() -> None:
    source = PRELUDE + (
        "async fn ident[T](value: T) -> T:\n    return value\n\n"
        "async fn run[T](task: Task[T]) -> T:\n    return await task\n\n"
        "async fn main() -> None:\n"
        "    let s: string = await ident('x')\n"
        "    let n: int32 = await run(fetch(2))\n"
    )
    assert messages(source) == []


def test_builtin_spawn_marks_a_test_async() -> None:
    analysis = analyze(PRELUDE + "test 'spawns':\n    let t = spawn(fetch(1))\n    assert_eq(await t, 1)\n")
    test = next(node for node in analysis["body"] if node.type == ASTType.TEST_DECLARATION)
    assert test.children[0].value.is_async is True


@pytest.mark.parametrize(
    "program",
    [
        "fn spawn(value: int32) -> int32:\n    return value\n\n"
        "test 'shadowed spawn':\n    let name = input()\n    assert_eq(spawn(1), 1)\n",
        "class Job:\n    fn spawn(self) -> int32:\n        return 1\n\n"
        "test 'method named spawn':\n    let name = input()\n    assert_eq(Job().spawn(), 1)\n",
    ],
)
def test_user_spawn_does_not_make_a_test_async(program: str) -> None:
    analysis = analyze(program)
    test = next(node for node in analysis["body"] if node.type == ASTType.TEST_DECLARATION)
    assert test.children[0].value.is_async is False
    assert analysis["uses_async"] is False


def test_user_task_class_wins_over_the_compiler_task() -> None:
    plain = (
        "class Task:\n    value: int32\n    fn new(self, value: int32) -> Self:\n        self.value = value\n\n"
        "fn main() -> None:\n    let xs: list[Task] = [Task(1)]\n    let o: Option[Task] = None\n"
    )
    assert messages(plain) == []
    generic = (
        "class Task[T]:\n    value: T\n    fn new(self, value: T) -> Self:\n        self.value = value\n\n"
        "fn main() -> None:\n    let t: Task[int32] = Task(1)\n    print(t.value)\n"
    )
    analysis = analyze(generic)
    assert analysis["uses_async"] is False
    assert not any(isinstance(kind, TaskType) for kind in analysis["node_types"].values())


def test_discarded_task_in_methods_tests_and_wrapped_functions() -> None:
    source = PRELUDE + (
        "fn deco(f: Callable[None]) -> Callable[None]:\n    return f\n\n"
        "class C:\n"
        "    fn m(self) -> None:\n        fetch(1)\n"
        "    static fn s() -> None:\n        fetch(2)\n"
        "    async fn a(self) -> None:\n        fetch(3)\n"
        "        fn inner() -> None:\n            fetch(4)\n"
        "        inner()\n\n"
        "@deco\nfn decorated() -> None:\n    fetch(5)\n\n"
        "export fn exported() -> None:\n    fetch(6)\n\n"
        "fn gen[T](x: T) -> None:\n    fetch(7)\n\n"
        "test 'plain':\n    fetch(8)\n\n"
        "fn main() -> None:\n    gen(1)\n    let n = match 1:\n        1 => fetch(9)\n        _ => fetch(10)\n"
    )
    lines = source.splitlines()
    expected = [index for index, line in enumerate(lines, 1) if line.strip().startswith("fetch(")]
    discarded = sorted({error.line for error in errors(source) if error.code == "E0309"})
    assert discarded == expected


def test_async_protocol_requirement_cannot_declare_effects() -> None:
    source = (
        "effect Log:\n    fn write(text: string) -> None:\n        ...\n\n"
        "protocol Source:\n    async fn read(self) -> int32 & {Log}\n"
    )
    assert "async functions cannot declare effects" in messages(source)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("    print(a == a)\n", "Task values have no =="),
        ("    let s: set[Job] = {a}\n", "Set element type 'Job' is not hashable"),
        ("    let s = {a}\n", "Set element type 'Job' is not hashable"),
        ("    let has = t in [t]\n", "Task values have no =="),
        ("    let has = a in [a]\n", "Task values have no =="),
    ],
)
def test_task_bans_reach_records_and_membership(body: str, message: str) -> None:
    source = PRELUDE + (
        "record Job:\n    task: Task[int32]\n\n"
        "async fn main() -> None:\n    let t = fetch(1)\n    let a = Job { task: t }\n" + body
    )
    assert message in messages(source)


@pytest.mark.parametrize(
    ("body", "target"),
    [
        ("    let r: { name: string, ... } = a\n", "row type '{name: string, ...}'"),
        ("    let n: Named = a\n", "protocol 'Named'"),
        ("    let ns: list[Named] = [a]\n", "protocol 'Named'"),
        ("    let o: Option[Job] = a\n    let n: Option[Named] = o\n", "protocol 'Named'"),
        ("    print(show(a))\n", "row type '{name: string, ...}'"),
        ("    let b = Box { name: 'b', item: fetch(2) }\n    let n: Named = b\n", "protocol 'Named'"),
    ],
)
def test_record_holding_a_task_cannot_become_a_protocol_or_row_value(body: str, target: str) -> None:
    source = PRELUDE + (
        "protocol Named:\n    name: string\n\n"
        "record Job:\n    name: string\n    tasks: list[Task[int32]]\n\n"
        "record Box[T]:\n    name: string\n    item: T\n\n"
        "fn show(v: { name: string, ... }) -> string:\n    return v.name\n\n"
        "async fn main() -> None:\n    let a = Job { name: 'a', tasks: [fetch(1)] }\n" + body
    )
    found = messages(source)
    assert any("holds a Task, so it cannot become a value of " + target in message for message in found), found
    # Without the Task, the same conversion is allowed.
    plain = source.replace("tasks: list[Task[int32]]", "tasks: list[int32]").replace("[fetch(1)]", "[1]")
    assert messages(plain.replace("item: fetch(2)", "item: 2")) == []


def test_generic_record_holding_a_task_cannot_become_a_protocol_value() -> None:
    source = PRELUDE + (
        "protocol Named:\n    name: string\n\n"
        "record Box[T]:\n    name: string\n    item: T\n\n"
        "fn wrap[T](value: Box[T]) -> Named:\n    return value\n\n"
        "async fn main() -> None:\n    let n = wrap(Box { name: 'a', item: fetch(1) })\n"
    )
    assert "Record 'Box[Task[int32]]' holds a Task, so it cannot become a value of protocol 'Named'" in messages(source)
    assert messages(source.replace("item: fetch(1)", "item: 1")) == []


@pytest.mark.parametrize("arguments", ["Box { name: 'a', item: fetch(1) }, b", "b, Box { name: 'a', item: fetch(1) }"])
def test_every_deferred_task_conversion_of_one_node_is_checked(arguments: str) -> None:
    source = PRELUDE + (
        "protocol Named:\n    name: string\n\n"
        "record Box[T]:\n    name: string\n    item: T\n\n"
        "fn both[T, U](x: Box[T], y: Box[U]) -> list[Named]:\n    return [x, y]\n\n"
        f"async fn main() -> None:\n    let b = Box {{ name: 'b', item: 1 }}\n    let n = both({arguments})\n"
    )
    assert "Record 'Box[Task[int32]]' holds a Task, so it cannot become a value of protocol 'Named'" in messages(source)


@pytest.mark.parametrize(
    ("helper", "target"),
    [
        ("fn wrap[T: Named](x: T) -> Named:\n    return x\n", "protocol 'Named'"),
        ("fn wrap[Q: row](v: { name: string, ...Q }) -> { name: string, ... }:\n    return v\n", "row type"),
    ],
)
def test_bounded_type_parameter_holding_a_task_cannot_become_a_protocol_value(helper: str, target: str) -> None:
    source = PRELUDE + (
        "protocol Named:\n    name: string\n\n"
        "record Job:\n    name: string\n    task: Task[int32]\n\n"
        + helper
        + "\nasync fn main() -> None:\n    let n = wrap(Job { name: 'a', task: fetch(1) })\n"
    )
    assert f"Record 'Job' holds a Task, so it cannot become a value of {target}" in "\n".join(messages(source))
    assert messages(source.replace("task: Task[int32]", "task: int32").replace("task: fetch(1)", "task: 1")) == []


def test_optional_task_is_tested_against_none_not_as_a_task() -> None:
    source = PRELUDE + "async fn main() -> None:\n    let o: Option[Task[int32]] = fetch(1)\n"
    assert messages(source + "    print(o is None)\n") == []
    # `==` with None compares no Task, so the Task ban does not reach it.
    assert messages(source + "    print(o == None)\n    print(None != o)\n") == []
    assert messages(source + "    print(o == fetch(1))\n") == ["Task values have no =="]


@pytest.mark.parametrize(
    ("helper", "call", "message"),
    [
        (
            "fn uniq[T](a: T) -> int64:\n    let s: set[T] = {a}\n    return len(s)\n",
            "uniq(t)",
            "Set element type 'Task[int32]' is not hashable",
        ),
        (
            "fn keyed[T](a: T) -> int64:\n    let m: map[T, int32] = {a: 1}\n    return len(m)\n",
            "keyed(t)",
            "Map key type 'Task[int32]' is not hashable",
        ),
        ("fn same[T](a: T, b: T) -> bool:\n    return a == b\n", "same(t, t)", "Task values have no =="),
        ("fn has[T](a: T, items: list[T]) -> bool:\n    return a in items\n", "has(t, [t])", "Task values have no =="),
    ],
)
def test_task_bans_apply_to_generic_specializations(helper: str, call: str, message: str) -> None:
    source = PRELUDE + helper + "\nasync fn main() -> None:\n    let t = fetch(1)\n    print(" + call + ")\n"
    assert message in messages(source)
    assert messages(source.replace("let t = fetch(1)", "let t = 1")) == []


@pytest.mark.parametrize(
    ("statement", "discarded"),
    [
        ("flag ? spawn(fetch(1)) : spawn(fetch(2))", False),
        ("match 1:\n        1 => spawn(fetch(1))\n        _ => spawn(fetch(2))", False),
        ("fetch(1) |> spawn", False),
        ("flag ? spawn(fetch(1)) : fetch(2)", True),
        ("o ?? fetch(4)", True),
    ],
)
def test_statements_that_only_spawn_are_not_discards(statement: str, discarded: bool) -> None:
    source = PRELUDE + (
        f"async fn main() -> None:\n    let flag = true\n    let o: Option[Task[int32]] = None\n    {statement}\n"
    )
    assert [error.code for error in errors(source)] == (["E0309"] if discarded else [])
