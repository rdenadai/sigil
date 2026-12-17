from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_reads_and_writes_global_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    value: int32 = 0

    fn new(value: int32) -> Box:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

let boxes: any[Box] = any(Box(1), Box(2))

fn main() -> None:
    boxes.value := 7
    print(boxes.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_narrows_global_junction_in_if_branch(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """let values: any[int32] = any(1, -2, 3)

fn main() -> None:
    if values > 0:
        print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 3)\n"


@E2E_SKIP
def test_native_compiler_dispatches_and_writes_global_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

let counters: any[Counter] = any(Counter(1), Counter(2))

fn main() -> None:
    counters.value := 7
    print(counters.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_reads_and_writes_imported_global_junction(tmp_path: Path) -> None:
    (tmp_path / "state.sl").write_text(
        """export class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

export let counters: any[Counter] = any(Counter(1), Counter(2))
""",
        encoding="utf-8",
    )
    result = run_program(
        tmp_path,
        """from state import counters

fn main() -> None:
    counters.value := 7
    print(counters.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_distributes_method_on_global_receiver(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1

let global_counter: Counter = Counter()

fn main() -> None:
    print(global_counter.add(any(1, 2)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2, 3)\n"
