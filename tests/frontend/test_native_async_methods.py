"""Exercise async method dispatch, specialization, and task frame ownership."""

from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_async_methods_retain_virtual_receivers_and_parameters(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """from std.language.weak import Weak

async fn delay(value: int32) -> int32:
    return value

class Source:
    pub value: int32

    fn new(value: int32):
        self.value = value

    pub async fn read(self, suffix: string) -> string:
        let value = await delay(self.value)
        return `base {value}{suffix}`

class Child(Source):
    fn new(value: int32):
        super(value)

    pub override async fn read(self, suffix: string) -> string:
        let value = await delay(self.value)
        return `child {value}{suffix}`

fn pending(source: Source, suffix: string) -> Task[string]:
    return source.read(suffix)

fn cancel_before_start() -> Weak[Child]:
    let source = Child(99)
    let weak = Weak(source)
    let task = source.read('cancelled')
    cancel(task)
    return weak

async fn main():
    print(cancel_before_start().get() is None)
    let task = pending(Child(41), `{42}`)
    print(await task)
    print(await pending(Source(12), '!'))
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(async_runtime=True, event_loop=True))
    assert (result.returncode, result.stdout, result.stderr) == (0, "true\nchild 4142\nbase 12!\n", "")


@pytest.mark.e2e
def test_native_async_methods_specialize_instance_and_static_types(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Box[T]:
    pub value: T

    fn new(value: T):
        self.value = value

    pub async fn get(self) -> T:
        return self.value

    pub async fn echo[U](self, other: U) -> U:
        let _ = await self.get()
        return other

    pub static async fn make(value: T) -> Box[T]:
        return Box[T](value)

async fn main():
    let box = await Box[string].make('saved')
    print(await box.get())
    print(await box.echo[int32](2))
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(async_runtime=True, event_loop=True))
    assert (result.returncode, result.stdout, result.stderr) == (0, "saved\n2\n", "")
