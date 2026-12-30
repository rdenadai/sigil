"""Check module decorator evaluation, invocation, and ownership."""

import json
from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.native_check import run_check
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_decorator_application_keeps_order_names_and_defaults(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn trace(prefix: string, delta: int32) -> Callable[Callable[int32, int32], Callable[int32, int32]]:
    print(`make {prefix}`)
    fn decorator(operation: Callable[int32, int32]) -> Callable[int32, int32]:
        print(`apply {prefix}`)
        fn decorated(value: int32) -> int32:
            print(`run {prefix}`)
            return operation(value) + delta
        return decorated
    return decorator

@trace('outer', 2)
@trace('inner', 3)
fn ordinary(value: int32 = 7) -> int32:
    print('run original')
    return value

fn main() -> None:
    print(ordinary())
    print(ordinary(value=12))
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (
        0,
        "make outer\nmake inner\napply inner\napply outer\n"
        "run outer\nrun inner\nrun original\n12\n"
        "run outer\nrun inner\nrun original\n17\n",
        "",
    )


@pytest.mark.e2e
@pytest.mark.parametrize("decoration", ["@plain", "@plain\n@keep", "@alias"])
def test_native_decorator_cannot_hide_an_undeclared_effect(
    native_codegen: Path, tmp_path: Path, decoration: str
) -> None:
    source = """effect Read:
    fn next() -> int32:
        ...

fn plain(f: Callable[int32]) -> Callable[int32]:
    return f

fn keep(f: Callable[int32] & {Read}) -> (Callable[int32] & {Read}):
    return f

const alias = plain

DECORATION
fn read() -> int32 & {Read}:
    return perform Read.next()

fn main() -> None:
    print(0)
""".replace("DECORATION", decoration)
    (tmp_path / "main.sl").write_text(source)
    checked = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert diagnostics[0]["code"] == "E0384"
    assert "effect 'Read'" in diagnostics[0]["message"]


@pytest.mark.e2e
def test_generic_decorators_initialize_once_per_concrete_type(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn register[T](c: ClassValue[T]) -> ClassValue[T]:
    print('class')
    return c

@register
class Box[T]:
    value: T
    fn new(value: T):
        self.value = value

fn same[T](op: Callable[T, T]) -> Callable[T, T]:
    return op

fn make[T](label: string) -> Callable[Callable[T, T], Callable[T, T]]:
    print(label)
    return same[T]

@make('function')
fn repeat_item[U](item: U) -> U:
    return item

fn main() -> None:
    let first = Box[int32](repeat_item[int32](3))
    let second = Box[int32](repeat_item[int32](4))
    let third = Box[string](repeat_item[string]('ok'))
    print(first.value)
    print(second.value)
    print(third.value)
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "class\nclass\nfunction\nfunction\n3\n4\nok\n", "")


@pytest.mark.e2e
@pytest.mark.parametrize("early", [True, False])
def test_decorator_static_dependencies(native_codegen: Path, tmp_path: Path, early: bool) -> None:
    source = """fn make() -> int32:
    return 1
fn decorate(f: Callable[int32]) -> Callable[int32]:
    fn replacement() -> int32:
        return BODY
    return replacement
@decorate
fn wrapped() -> int32:
    return ORIGINAL
class Settings:
    pub static value: int32 = make()
"""
    read = "Settings.value"
    program = source.replace("BODY", read if early else "1").replace("ORIGINAL", "1" if early else read)
    (tmp_path / "main.sl").write_text(program, encoding="utf-8")
    checked = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    assert checked.returncode == 0, checked.stderr
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    if early:
        assert [(item["code"], item["line"], item["note"]) for item in diagnostics] == [
            ("E0367", 11, "The statement on line 8 runs first and can reach it")
        ]
    else:
        assert diagnostics == []


@pytest.mark.e2e
def test_local_class_decorator_retains_scope_error(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main() -> None:
    @register
    class NestedService:
        value: int32 = 1
""",
        encoding="utf-8",
    )
    checked = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    [issue] = json.loads(checked.stdout)["diagnostics"]
    assert (issue["code"], issue["line"], issue["message"]) == (
        "E0371",
        3,
        "Class decorators are only supported at module scope",
    )


@pytest.mark.e2e
def test_async_decorator_returns_the_task_directly(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn trace(f: Callable[int32, Task[int32]]) -> Callable[int32, Task[int32]]:
    return f

@trace
async fn fetch(id: int32) -> int32:
    return id

async fn main() -> None:
    print(await fetch(1))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(async_runtime=True))
    assert (result.returncode, result.stdout, result.stderr) == (0, "1\n", "")


@pytest.mark.e2e
def test_decorator_preserves_inferred_blocking_for_async_callers(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn trace(action: Callable[string]) -> Callable[string]:
    return action

@trace
fn read() -> string:
    return input()

async fn go() -> string:
    return read()

fn main() -> None:
    print('ok')
""",
        encoding="utf-8",
    )
    checked = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    [issue] = json.loads(checked.stdout)["diagnostics"]
    assert (issue["code"], issue["line"], issue["column"]) == ("E0374", 9, 12)
