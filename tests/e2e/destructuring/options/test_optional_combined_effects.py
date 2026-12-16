"""Optional method calls with suspension for docs/examples/04-expert/20-effects.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(("box", "expected"), [("Box()", "argument\nbody\n5\n"), ("None", "0\n")])
def test_optional_receiver_argument_and_method_suspend(tmp_path: Path, box: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn box() -> Option[Box]:
        ...
    fn argument() -> int32:
        ...
    fn body() -> int32:
        ...
class Box:
    pub fn add(self, value: int32) -> int32 & {Choice}:
        return value + perform Choice.body()
fn choose() -> int32 & {Choice}:
    return (perform Choice.box())?.add(perform Choice.argument()) ?? 0
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.box() => resume BOX
        effect Choice.argument():
            print('argument')
            return resume 2
        effect Choice.body():
            print('body')
            return resume 3
    print(result)
""".replace("BOX", box),
        expected,
    )


def test_optional_receiver_argument_and_method_resume_multiple_times(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn box() -> Option[Box]:
        ...
    fn argument() -> int32:
        ...
    fn body() -> int32:
        ...
class Box:
    pub fn add(self, value: int32) -> int32 & {Choice}:
        print(value)
        return value + perform Choice.body()
fn choose() -> int32 & {Choice}:
    return (perform Choice.box())?.add(perform Choice.argument()) ?? 0
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.box() => resume Box()
        effect Choice.argument():
            let first = resume 2
            let second = resume 4
            return first + second
        effect Choice.body():
            let first = resume 10
            let second = resume 20
            return first + second
    print(result)
""",
        "2\n4\n72\n",
    )


@pytest.mark.parametrize(
    ("receiver", "handler", "expected"),
    [
        ("Outer(Inner())", "return resume (8, 9)", "2 3\n4\n"),
        ("None", "return resume (8, 9)", "8 9\n4\n"),
        ("None", "abort 7", "7\n"),
    ],
)
def test_chained_optional_assignment_with_effectful_fallback(
    tmp_path: Path, receiver: str, handler: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn argument() -> int32:
        ...
    fn fallback() -> tuple[int32, int32]:
        ...
class Inner:
    pub fn pair(self, value: int32) -> tuple[int32, int32]:
        return (value, value + 1)
class Outer:
    pub inner: Inner
    fn new(inner: Inner):
        self.inner = inner
fn choose(value: Option[Outer]) -> int32 & {Choice}:
    let left: int32 = 0
    let right: int32 = 0
    (left, right) := value?.inner?.pair(perform Choice.argument()) ?? perform Choice.fallback()
    print(`{left} {right}`)
    return 4
fn main() -> None:
    let result: int32 = handle choose(RECEIVER):
        effect Choice.argument() => resume 2
        effect Choice.fallback():
            HANDLER
    print(result)
""".replace("RECEIVER", receiver).replace("HANDLER", handler),
        expected,
    )


def test_chained_optional_assignment_abort_preserves_destinations(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn argument() -> int32:
        ...
    fn fallback() -> tuple[int32, int32]:
        ...
class Inner:
    pub fn pair(self, value: int32) -> tuple[int32, int32]:
        return (value, value + 1)
class Outer:
    pub inner: Inner
    fn new(inner: Inner):
        self.inner = inner
fn choose(value: Option[Outer]) -> int32 & {Choice}:
    let left: int32 = 1
    let right: int32 = 2
    try:
        (left, right) := value?.inner?.pair(perform Choice.argument()) ?? perform Choice.fallback()
        return left + right
    finally:
        print(`{left} {right}`)
fn main() -> None:
    let result: int32 = handle choose(None):
        effect Choice.argument() => resume 3
        effect Choice.fallback() => abort 7
    print(result)
""",
        "1 2\n7\n",
    )
