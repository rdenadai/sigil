"""Async requirements and Self. Coverage: docs/examples/03-advanced/16-protocols.sl."""

import json
from pathlib import Path

import pytest

from src.cli.command import main
from src.runtime_sources import RuntimeParts
from tests.frontend.native_check import run_check
from tests.frontend.test_native_objects import build_and_run

READER = """protocol Reader:
    async fn another(self) -> Self
    fn value(self) -> int32

class Increment:
    pub async fn another(self) -> Self:
        return self
    pub fn value(self) -> int32:
        return 42
"""
DIRECT = (
    READER
    + """
async fn main() -> None:
    let reader: Reader = Increment()
    let result = await reader.another()
    print(result.value())
"""
)
BOUND = (
    READER
    + """
fn callback(reader: Reader) -> Callable[Task[Reader]]:
    return reader.another

async fn main() -> None:
    let next = callback(Increment())
    let result = await next()
    print(result.value())
"""
)
GENERIC = BOUND.replace(
    "callback(reader: Reader) -> Callable[Task[Reader]]", "callback[T: Reader](reader: T) -> Callable[Task[T]]"
)
STATIC = """protocol Loader:
    static async fn load() -> Self

class Page:
    pub amount: int32 = 42
    pub static async fn load() -> Page:
        return Page()

fn factory[T: Loader]() -> Callable[Task[T]]:
    return T.load

async fn main() -> None:
    let create = factory[Page]()
    let item = await create()
    print(item.amount)
"""

pytestmark = pytest.mark.parametrize(
    "source", [DIRECT, BOUND, GENERIC, STATIC], ids=["direct", "bound", "generic", "static"]
)


def test_async_self_analysis(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], source: str
) -> None:
    entry = tmp_path / "main.sl"
    entry.write_text(source)
    args = ["--format=json", str(entry)]
    assert main(["check", *args]) == 0
    expected = json.loads(capsys.readouterr().out)["diagnostics"]
    assert expected == []
    result = run_check(native_check_binary, tmp_path, *args)
    assert (result.returncode, result.stderr) == (0, "")
    assert json.loads(result.stdout)["diagnostics"] == expected


@pytest.mark.e2e
def test_async_self_result_remains_callable(native_codegen: Path, tmp_path: Path, source: str) -> None:
    (tmp_path / "main.sl").write_text(source)
    runtime = RuntimeParts(async_runtime=True, event_loop=True)
    result = build_and_run(native_codegen, tmp_path, runtime=runtime)
    assert (result.returncode, result.stdout, result.stderr) == (0, "42\n", "")
