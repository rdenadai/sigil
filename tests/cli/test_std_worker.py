"""Imports, types and rules of `std.concurrent.worker`.

Coverage program: docs/examples/04-expert/21f-workers.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.analyzer.symbols import qualified_codegen_name
from src.analyzer.types import INT32, WorkerType
from tests.cli.std_modules import analyze

IMPORTS = (
    "import std.concurrent.worker as worker\nfrom std.concurrent.worker import Worker, Sender, Receiver, WorkerError\n"
    "import std.system.shared as shared\nfrom std.system.shared import SharedBuffer\n\n"
)
DECLARATIONS = (
    "class Account:\n    pub total: int32\n\n    pub fn new(self, total: int32) -> None:\n        self.total = total\n\n"
    "record Point:\n    x: int32\n    names: list[string]\n\n"
    "record Pair[T]:\n    left: T\n    right: Option[T]\n\n"
    "protocol Named:\n    fn name(self) -> string\n\n"
    "effect Ask:\n    fn ask() -> int32:\n        ...\n\n"
    "fn double(x: int32) -> int32:\n    return x * 2\n\n"
    "async fn slow(x: int32) -> string:\n    return 'x'\n\n"
    "fn identity[T](x: T) -> T:\n    return x\n\n"
    "fn asks(x: int32) -> int32 & {Ask}:\n    return x + perform Ask.ask()\n\n"
    "fn reads(x: int32) -> string:\n    return input()\n\n"
    "fn two(x: int32, y: int32) -> int32:\n    return x + y\n\n"
    "fn nothing() -> int32:\n    return 1\n\n"
)


def errors(tmp_path: Path, source: str) -> str:
    """Return the codes and the messages of a program that does not pass the analysis."""
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, source)
    return "\n".join(f"{error.code}: {error}" for error in caught.value.exceptions)  # type: ignore[attr-defined]


def program(*lines: str, declarations: str = "") -> str:
    body = "".join(f"    {line}\n" for line in lines)
    return f"{IMPORTS}{DECLARATIONS}{declarations}async fn main() -> Result[None, WorkerError]:\n{body}    return Ok(None)\n"


def test_every_export_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        program(
            "let started: Result[Worker[int32], WorkerError] = worker.spawn(double, x=1)",
            "let w: Worker[int32] = try started",
            "let joined: Result[int32, WorkerError] = await worker.join(worker=w)",
            "worker.cancel(worker=w)",
            "let ends: tuple[Sender[string], Receiver[string]] = try worker.channel[string](capacity=4)",
            "let (tx, rx) = ends",
            "let sent: Result[None, WorkerError] = await worker.send(sender=tx, value='a')",
            "let got: Result[Option[string], WorkerError] = await worker.recv(receiver=rx)",
            "worker.close(sender=tx)",
            "let cores: int32 = worker.cpu_count()",
        ),
    )


def test_a_worker_with_an_async_entry_has_the_result_of_the_task(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        program("let w: Worker[string] = try worker.spawn(slow, 1)", "let s: string = try await worker.join(w)"),
    )


def test_the_channel_takes_its_type_from_the_declaration(tmp_path: Path) -> None:
    analyze(tmp_path, program("let ends: tuple[Sender[Point], Receiver[Point]] = try worker.channel(4)"))


@pytest.mark.parametrize(
    "call",
    [
        "worker.spawn(double, 1)",
        "worker.spawn(identity[int32], 1)",
        "worker.spawn(identity[Point], Point { x: 1, names: [] })",
        "worker.spawn(reads, 1)",
        "worker.spawn(tools.half, 4)",
        "worker.spawn(half, 4)",
        "worker.spawn(process.id_of, 1)",
    ],
)
def test_the_name_of_a_top_level_function_starts_a_worker(tmp_path: Path, call: str) -> None:
    tools = "module tools\n\nexport fn half(x: int32) -> int32:\n    return x // 2\n"
    source = "import tools\nfrom tools import half\n" + program(f"let _ = try {call}")
    source = source.replace("process.id_of", "worker_id").replace(
        "async fn main", "fn worker_id(x: int32) -> int32:\n    return x\n\nasync fn main"
    )
    analyze(tmp_path, source, tools=tools)


@pytest.mark.parametrize(
    "lines",
    [
        ("let _ = worker.spawn(lambda x => x, 1)",),
        ("let f: Callable[int32, int32] = double", "let _ = worker.spawn(f, 1)"),
        ("let fs = [double]", "let _ = worker.spawn(fs[0], 1)"),
        ("fn inner(x: int32) -> int32:", "    return x", "let _ = worker.spawn(inner, 1)"),
        ("let a = Runner(1)", "let _ = worker.spawn(a.run, 1)"),
        ("let _ = worker.spawn(tripled, 1)",),
        ("let _ = worker.spawn(entry=double, x=1)",),
        ("let _ = worker.spawn(...(double, 1))",),
        ("let _ = worker.spawn()",),
    ],
)
def test_no_other_value_starts_a_worker(tmp_path: Path, lines: tuple[str, ...]) -> None:
    declarations = (
        "class Runner:\n    pub base: int32\n\n    pub fn new(self, base: int32) -> None:\n        self.base = base\n\n"
        "    pub fn run(self, x: int32) -> int32:\n        return x + self.base\n\n"
        "fn wrap(f: Callable[int32, int32]) -> Callable[int32, int32]:\n    return f\n\n"
        "@wrap\nfn tripled(x: int32) -> int32:\n    return x * 3\n\n"
    )
    assert "E0330" in errors(tmp_path, program(*lines, declarations=declarations))


@pytest.mark.parametrize(
    ("call", "code", "text"),
    [
        ("worker.spawn(two, 1)", "E0306", "'y'"),
        ("worker.spawn(two, x=1)", "E0306", "'y'"),
        ("worker.spawn(nothing, 1)", "E0306", ""),
        ("worker.spawn(two, 1, 2, 3)", "E0306", ""),
        ("worker.spawn(two, 1, z=2)", "E0363", "'z'"),
        ("worker.spawn(two, 1, x=2)", "E0363", "'x'"),
        ("worker.spawn(two, 1, 'a')", "E0307", "string"),
        ("worker.spawn(identity, 1)", "E0372", "identity"),
        ("worker.spawn[int32, int32](double, 1)", "E0372", "worker.spawn"),
    ],
)
def test_the_arguments_are_those_of_the_entry(tmp_path: Path, call: str, code: str, text: str) -> None:
    message = errors(tmp_path, program(f"let _ = {call}"))
    assert message.startswith(code) and text in message


def test_an_error_of_the_entry_is_one_of_the_join(tmp_path: Path) -> None:
    entries = (
        "async fn open(x: int32) -> Result[int32, Error]:\n    return Ok(x)\n\n"
        "fn send(x: int32) -> Result[None, WorkerError]:\n    return Ok(None)\n\n"
        "fn check(x: int32) -> Result[int32, string]:\n    return Ok(x)\n\n"
        "fn first[T](x: T) -> Result[T, Error]:\n    return Ok(x)\n\n"
        "fn begin[T](x: T) -> Result[Worker[T], WorkerError]:\n    return worker.spawn(first[T], x)\n\n"
        "fn failed() -> Result[int32, Error]:\n    return Ok(1)\n\n"
    )
    lines = (
        "let a: Worker[int32] = try worker.spawn(open, 1)",
        "let b: Worker[None] = try worker.spawn(send, 1)",
        "let c: Worker[Result[int32, string]] = try worker.spawn(check, 1)",
        "let d: Worker[string] = try begin('a')",
        # The caller has a type for the Result of an entry that gives any value.
        "let e: Worker[Result[int32, WorkerError]] = try worker.spawn(identity[Result[int32, WorkerError]], Ok(1))",
        "let f: Result[int32, WorkerError] = worker.sendable(failed())",
    )
    analyze(tmp_path, program(*lines, declarations=entries))


@pytest.mark.parametrize("result", ["Option[Result[int32, Error]]", "Result[Error, Error]", "Result[Account, Error]"])
def test_an_error_crosses_only_as_the_error_of_the_entry(tmp_path: Path, result: str) -> None:
    entry = f"fn work(x: int32) -> {result}:\n    return work(x)\n\n"
    assert "E0329" in errors(tmp_path, program("let _ = worker.spawn(work, 1)", declarations=entry))


def test_an_entry_with_an_effect_is_rejected(tmp_path: Path) -> None:
    message = errors(tmp_path, program("let _ = worker.spawn(asks, 1)"))
    assert "E0331" in message and "Ask" in message


SENDABLE = (
    "None",
    "bool",
    "byte",
    "char",
    "int8",
    "int64",
    "float32",
    "complex",
    "string",
    "array[string, 2]",
    "list[map[string, set[int32]]]",
    "tuple[int32, string]",
    "tuple[string, ...]",
    "Option[Point]",
    "Result[int32, string]",
    "Union[int32, string]",
    "Pair[Point]",
    "SharedBuffer",
    "Matrix[float64]",
    "list[Matrix[bool]]",
    "Sender[int32]",
    "Receiver[list[string]]",
    "list[Sender[Receiver[int32]]]",
)


@pytest.mark.parametrize("kind", SENDABLE)
def test_sendable_types(tmp_path: Path, kind: str) -> None:
    entry = f"fn work(value: {kind}) -> int32:\n    return 1\n\n"
    start = f"fn start(value: {kind}) -> None:\n    let _ = worker.spawn(work, value)\n    let _ = worker.channel[{kind}](1)\n\n"
    analyze(tmp_path, program(declarations=entry + start))


@pytest.mark.parametrize(
    ("kind", "part"),
    [
        ("Account", "Account"),
        ("list[Account]", "Account"),
        ("tuple[int32, Option[Account]]", "Account"),
        ("map[string, Account]", "Account"),
        ("Named", "Named"),
        ("Callable[int32, int32]", "callable"),
        ("Iterator[int32]", "Iterator[int32]"),
        ("Task[int32]", "Task[int32]"),
        ("Worker[int32]", "Worker[int32]"),
        ("Union[int32, Account]", "Account"),
    ],
)
def test_types_that_do_not_cross(tmp_path: Path, kind: str, part: str) -> None:
    """The argument, the result and the messages follow one rule."""
    start = f"fn start(value: {kind}) -> None:\n    let _ = worker.spawn(work, value)\n\n"
    argument = f"fn work(value: {kind}) -> int32:\n    return 1\n\n{start}"
    message = errors(tmp_path, program(declarations=argument))
    assert "E0329" in message and part in message
    result = f"fn work(value: int32) -> Option[{kind}]:\n    return None\n\n"
    message = errors(tmp_path, program("let _ = worker.spawn(work, 1)", declarations=result))
    assert "E0329" in message and f"it holds '{part}" in message
    assert "E0329" in errors(tmp_path, program(f"let _ = worker.channel[{kind}](1)"))


def test_a_junction_does_not_cross(tmp_path: Path) -> None:
    assert "E0329" in errors(tmp_path, program("let _ = worker.channel[any[int32]](1)"))


@pytest.mark.parametrize("entry", ["echo[any[int32]]", "echo[Option[all[int32]]]", "made[any[int32]]"])
def test_a_junction_in_a_written_type_argument_does_not_cross(tmp_path: Path, entry: str) -> None:
    generic = "fn echo[T](x: T) -> int32:\n    return 1\n\nfn made[T](x: int32) -> list[T]:\n    return []\n\n"
    message = errors(tmp_path, program(f"let _ = worker.spawn({entry}, 1)", declarations=generic))
    assert "E0329" in message and "E0307" not in message


@pytest.mark.parametrize(
    ("entry", "call", "kind"),
    [
        ("fn work(x: any[int32]) -> int32:\n    return 1", "spawn(work, any(1, 2))", "any[int32]"),
        ("fn work(x: Option[all[int32]]) -> int32:\n    return 1", "spawn(work, None)", "all[int32]"),
        ("fn work(x: int32) -> any[int32]:\n    return any(1, x)", "spawn(work, 1)", "any[int32]"),
        ("async fn work(x: int32) -> any[int32]:\n    return any(1, x)", "spawn(work, 1)", "any[int32]"),
        ("fn work[T](x: any[T]) -> int32:\n    return 1", "spawn(work[int32], any(1, 2))", "any[T]"),
    ],
)
def test_an_entry_with_a_junction_names_the_junction(tmp_path: Path, entry: str, call: str, kind: str) -> None:
    message = errors(tmp_path, program(f"let _ = worker.{call}", declarations=f"{entry}\n\n"))
    assert message.startswith("E0329") and f"'{kind}'" in message
    assert "E0307" not in message


def test_an_async_result_must_be_sendable_too(tmp_path: Path) -> None:
    entry = "async fn open(x: int32) -> Account:\n    return Account(x)\n\n"
    assert "E0329" in errors(tmp_path, program("let _ = worker.spawn(open, 1)", declarations=entry))


def test_a_generic_function_is_checked_where_its_types_are_known(tmp_path: Path) -> None:
    generic = "fn start[T](value: T) -> None:\n    let _ = worker.spawn(identity[T], value)\n\n"
    analyze(tmp_path, program("start(1)", "start(['a'])", declarations=generic))
    message = errors(tmp_path, program("start(Account(1))", declarations=generic))
    assert "E0329" in message and "Account" in message


def test_a_generic_base_class_is_checked_with_the_types_of_the_subclass(tmp_path: Path) -> None:
    classes = (
        "class Base[T]:\n    fn open(self) -> bool:\n        let _ = worker.channel[T](1)\n        return true\n\n"
        "class Middle[U](Base[list[U]]):\n    pub size: int32 = 1\n\n"
    )
    for base in ("Base[int32]", "Middle[Point]"):
        analyze(tmp_path, program(declarations=f"{classes}class Last({base}):\n    pub more: int32 = 1\n\n"))
    for base in ("Base[Account]", "Middle[Account]"):
        message = errors(tmp_path, program(declarations=f"{classes}class Last({base}):\n    pub more: int32 = 1\n\n"))
        assert "E0329" in message and "Account" in message
    assert "E0329" in errors(tmp_path, program("let _ = Middle[Account]()", declarations=classes))


@pytest.mark.parametrize(
    "line",
    [
        "let start = worker.spawn",
        "let start = worker.spawn[int32, int32]",
        "let open = worker.channel[int32]",
        "let both = [worker.channel]",
    ],
)
def test_spawn_and_channel_are_only_called(tmp_path: Path, line: str) -> None:
    assert "can only be called" in errors(tmp_path, program(line))


@pytest.mark.parametrize(
    "line",
    ["let a: Worker = 1", "let a: Sender[int32, int32] = 1", "let a: Receiver[Missing] = 1", "let a = Worker(1)"],
)
def test_the_handle_types_have_one_type_argument_and_no_constructor(tmp_path: Path, line: str) -> None:
    errors(tmp_path, program(line))


@pytest.mark.parametrize(
    "line",
    ["let _ = tx == tx", "print(tx)", "let _ = {tx}", "let _: map[Sender[int32], int32] = {}", "print(string(rx))"],
)
def test_a_handle_has_no_equality_text_or_hash(tmp_path: Path, line: str) -> None:
    errors(tmp_path, program("let (tx, rx) = try worker.channel[int32](1)", line))


def test_the_fields_of_a_record_decide(tmp_path: Path) -> None:
    records = "record Ends:\n    out: Sender[int32]\n\nrecord Waits:\n    task: Task[int32]\n\n"
    analyze(tmp_path, program("let _ = worker.channel[Ends](1)", declarations=records))
    message = errors(tmp_path, program("let _ = worker.channel[list[Waits]](1)", declarations=records))
    assert "E0329" in message and "it holds 'Task[int32]'" in message


def test_the_builtins_spawn_and_cancel_stay_what_they_are(tmp_path: Path) -> None:
    analyze(tmp_path, program("let task = spawn(slow(1))", "cancel(task)", "let _ = try worker.spawn(slow, 1)"))


def test_the_names_can_be_imported_directly(tmp_path: Path) -> None:
    source = program("let w = try start(double, 1)", "let n: int32 = try await join(w)")
    analyze(tmp_path, "from std.concurrent.worker import spawn as start, join\n" + source)


def test_the_type_name_matches_the_name_of_the_module(tmp_path: Path) -> None:
    assert WorkerType(INT32).name == f"{qualified_codegen_name('std.concurrent.worker', 'Worker')}[int32]"


def test_an_entry_can_be_pure_or_print_or_change_its_own_variables(tmp_path: Path) -> None:
    source = (
        "let count: int32 = 0\n\npure fn half(x: int32) -> int32:\n    return x // 2\n\n"
        "fn loud(x: int32) -> int32:\n    print(x)\n    count += x\n    return count\n\n"
        "fn main():\n    let _ = worker.spawn(half, 4)\n    let _ = worker.spawn(loud, 4)\n"
    )
    analyze(tmp_path, IMPORTS + source)


@pytest.mark.parametrize(
    "call", ["spawn(double, 1)", "channel[int32](1)", "cancel(started)", "close(out)", "send(out, 1)", "cpu_count()"]
)
def test_a_pure_function_uses_no_worker(tmp_path: Path, call: str) -> None:
    """docs/examples/04-expert/29-pure-functions.sl"""
    source = f"pure fn quiet(started: Worker[int32], out: Sender[int32]) -> int32:\n    let _ = worker.{call}\n    return 1\n"
    assert "E0390" in errors(tmp_path, IMPORTS + DECLARATIONS + source)
