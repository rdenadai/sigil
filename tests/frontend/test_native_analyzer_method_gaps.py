"""Method values in generic and protocol code. See docs/examples/02-intermediate/35-methods-as-values.sl."""

import json
from pathlib import Path

import pytest

from src.cli.command import main
from src.runtime_sources import RuntimeParts
from tests.frontend.native_check import run_check
from tests.frontend.test_native_objects import build_and_run

FACTORY = """protocol Factory:
    static fn make(amount: int32) -> Self

class Meter:
    pub amount: int32
    fn new(amount: int32):
        self.amount = amount
    pub static fn make(amount: int32) -> Self:
        return Meter(amount)

fn factory[T: Factory]() -> Callable[int32, T]:
    return T.make
fn main():
    let create = factory[Meter]()
    let meter = create(42)
    print(meter.amount)
"""

ASYNC_READER = """protocol Reader[T]:
    async fn read(self, value: T) -> T

class Increment:
    pub async fn read(self, value: int32) -> int32:
        return value + 1

fn callback(reader: Reader[int32]) -> Callable[int32, Task[int32]]:
    return reader.read
async fn main() -> Result[None, Error]:
    let read = callback(Increment())
    print(await read(41))
    return Ok(None)
"""


@pytest.mark.parametrize(
    ("source", "code"),
    [
        pytest.param(FACTORY, None, id="static-requirement"),
        pytest.param(ASYNC_READER, None, id="async-protocol"),
        pytest.param(
            "protocol P:\n    fn size(self) -> int32\nfn f[T: P]():\n    let _ = T.size\n",
            "E0362",
            id="instance-requirement-on-type",
        ),
        pytest.param(
            "protocol P:\n    fn size(self) -> int32\nfn f[T: P](item: T):\n    item.missing()\n",
            "E0362",
            id="missing-bounded-method",
        ),
        pytest.param(
            "protocol P:\n    fn size(self) -> int32\nprotocol Q:\n    fn show(self) -> string\n"
            "fn f[T: P & Q](item: T):\n    item.missing()\n",
            "E0362",
            id="missing-joined-bound-method",
        ),
        pytest.param(
            "protocol P:\n    static fn make(i: int32) -> Self\nfn f[T: P]():\n    T.make\n",
            "E0371",
            id="discarded-requirement",
        ),
        pytest.param(
            "class Box:\n    fn new(value: int32):\n        print(value)\nfn main():\n    let _ = Box.new\n",
            "E0362",
            id="constructor-as-value",
        ),
        pytest.param(
            "class Box:\n    pub amount: int32 = 42\nfn main():\n    Box.amount()\n",
            "E0362",
            id="field-called-on-class",
        ),
        pytest.param(
            "class Box:\n    pub fn show(self, n: int32) -> string:\n        return n.to_string()\n"
            "fn main():\n    let box = Box()\n    print(box.show.len())\n",
            "E0371",
            id="uncalled-method-with-arguments",
        ),
    ],
)
def test_method_reads_match_reference(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], source: str, code: str | None
) -> None:
    entry = tmp_path / "main.sl"
    entry.write_text(source)
    args = ["--format=json", str(entry)]
    assert main(["check", *args]) == 0
    expected = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [issue["code"] for issue in expected] == ([] if code is None else [code])
    result = run_check(native_check_binary, tmp_path, *args)
    assert (result.returncode, result.stderr) == (0, "")
    assert json.loads(result.stdout)["diagnostics"] == expected


@pytest.mark.e2e
@pytest.mark.parametrize("source", [FACTORY, ASYNC_READER], ids=["static-requirement", "async-protocol"])
def test_native_method_value_dispatch(native_codegen: Path, tmp_path: Path, source: str) -> None:
    (tmp_path / "main.sl").write_text(source)
    runtime = RuntimeParts(async_runtime=True, event_loop=True) if source == ASYNC_READER else None
    result = build_and_run(native_codegen, tmp_path, runtime=runtime)
    assert (result.returncode, result.stdout, result.stderr) == (0, "42\n", "")
