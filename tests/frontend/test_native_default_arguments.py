"""Check native argument binding and lifetimes of omitted defaults."""

from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_evaluates_named_arguments_then_lexical_defaults(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "labels.sl").write_text(
        """module labels
const prefix = 'd-'
fn mark(value: string) -> string:
    print(`default {value}`)
    return `{prefix}{value}`
export fn label(first: string, second: string = mark(first), third: string = mark(second)) -> string:
    return `{first}|{second}|{third}`
"""
    )
    (tmp_path / "main.sl").write_text(
        """import labels as api
fn written(value: string) -> string:
    print(`written {value}`)
    return `{value}`
fn main():
    let prefix = 'caller'
    let first = 'shadow'
    print(api.label(third=written('third'), first=written('first')))
    print(api.label(first='plain'))
    print(`{prefix} {first}`)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "written third\nwritten first\ndefault first\nfirst|d-first|third\n"
        "default plain\ndefault d-plain\nplain|d-plain|d-d-plain\ncaller shadow\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_binds_constructor_and_method_defaults(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "entries.sl").write_text(
        """module entries
export class Entry:
    pub name: string
    fn new(self, prefix: string, name: string = `{prefix}!`):
        self.name = name
    pub fn describe(self, label: string, suffix: string = `{label}:{self.name}`) -> string:
        return suffix
    pub static fn make(prefix: string, suffix: string = `{prefix}?`) -> Entry:
        return Entry(name=suffix, prefix=prefix)
"""
    )
    (tmp_path / "main.sl").write_text(
        """from entries import Entry
fn main():
    let item = Entry(prefix='cargo')
    print(item.describe(label='open'))
    print(item.describe(suffix='given', label='unused'))
    let static_item = Entry.make(prefix='static')
    print(static_item.describe('ready'))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "open:cargo!\ngiven\nready:static?\n", "")


@pytest.mark.e2e
def test_native_codegen_evaluates_async_defaults_before_running_each_task(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn fresh() -> list[string]:
    print('default')
    return [`item-{1}`]
async fn compute(values: list[string] = fresh()) -> int64:
    print('task')
    values.append('new')
    return values.len()
async fn main():
    let first = compute()
    let second = compute()
    print('created')
    print(await first)
    print(await second)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(async_runtime=True))
    assert (result.returncode, result.stdout, result.stderr) == (0, "default\ndefault\ncreated\ntask\n2\ntask\n2\n", "")


@pytest.mark.e2e
def test_native_codegen_unwinds_written_arguments_when_a_default_propagates(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """record Failure:
    message: string
fn checked(fail: bool) -> Result[int32, Failure]:
    if fail:
        return Err(Failure { message: `failed-{1}` })
    return Ok(7)
fn run(text: string, fail: bool, n: int32 = try checked(fail)) -> Result[int32, Failure]:
    print(text)
    return Ok(n)
fn caller(fail: bool) -> Result[int32, Failure]:
    return run(`argument-{2}`, fail)
fn main():
    print(match caller(false):
        Ok(number) => `ok-{number}`
        Err(error) => error.message)
    print(match caller(true):
        Ok(number) => `ok-{number}`
        Err(error) => error.message)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "argument-2\nok-7\nfailed-1\n", "")
