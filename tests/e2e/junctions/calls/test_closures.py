from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_returns_nested_capturing_callable_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make() -> any[all[Callable[int32, int32]]]:
    let offset: list[int32] = [5]
    fn add(value: int32) -> int32:
        return value + offset.get(0)
    let operation: Callable[int32, int32] = add
    return any(all(operation, operation))

fn main() -> None:
    let actions: any[all[Callable[int32, int32]]] = make()
    print(actions(1))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(6, 6))\n"


@E2E_SKIP
def test_native_compiler_invokes_capturing_callable_junction_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let offset: list[int32] = [5]
    fn add(value: int32) -> int32:
        return value + offset.get(0)

    let operation: Callable[int32, int32] = add
    let actions: any[Callable[int32, int32]] = any(operation)
    print(actions(1))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
def test_native_compiler_returns_capturing_callable_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make() -> any[Callable[int32, int32]]:
    let offset: list[int32] = [5]
    fn add(value: int32) -> int32:
        return value + offset.get(0)
    let operation: Callable[int32, int32] = add
    return any(operation)

fn main() -> None:
    let actions: any[Callable[int32, int32]] = make()
    print(actions(1))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6)\n"


@E2E_SKIP
def test_native_compiler_distributes_method_call_on_captured_scalar_receiver(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn add(self, amount: int32) -> int32:
        return self.value + amount

fn main() -> None:
    let counter: Counter = Counter(10)
    fn run() -> any[int32]:
        return counter.add(any(1, 2))
    print(run())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11, 12)\n"


@E2E_SKIP
def test_native_compiler_uses_captured_junction_receiver_over_global_name(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class GlobalCounter:
    value: int32 = 0

    fn new(value: int32) -> GlobalCounter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

let counters: any[GlobalCounter] = any(GlobalCounter(90))

fn main() -> None:
    let counters: any[Counter] = any(Counter(1), Counter(2))
    fn current_values() -> any[int32]:
        return counters.current()
    print(current_values())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_writes_junction_field_through_capture_with_global_shadow(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class GlobalBox:
    pub value: int32 = 0

    fn new(value: int32) -> GlobalBox:
        self.value := value
        return self

class Box:
    pub value: int32 = 0

    fn new(value: int32) -> Box:
        self.value := value
        return self

let boxes: any[GlobalBox] = any(GlobalBox(90))

fn main() -> None:
    let boxes: any[Box] = any(Box(1), Box(2))
    fn update() -> None:
        boxes.value := 7
        return None

    update()
    print(boxes.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_writes_junction_field_through_capture_without_global(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    pub value: int32 = 0

fn main() -> None:
    let boxes: any[Box] = any(Box(), Box())
    fn update() -> None:
        boxes.value := 7
        return None

    update()
    print(boxes.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_resolves_captured_global_junction_receiver(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

let counters: any[Counter] = any(Counter(90))

fn main() -> None:
    let counters: any[Counter] = any(Counter(1), Counter(2))
    fn current_values() -> any[int32]:
        return counters.current()
    print(current_values())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_distributes_calls_through_capturing_closures(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let offset: int32 = 5
    fn add_offset(value: int32) -> int32:
        return value + offset

    let values: any[int32] = add_offset(any(1, 2))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(6, 7)\n"


@E2E_SKIP
def test_native_compiler_distributes_capturing_closure_over_nested_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let offset: int32 = 5
    fn add_offset(value: int32) -> int32:
        return value + offset

    let nested: any[all[int32], int32] = any(all(1, 2), 3)
    print(add_offset(nested))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(6, 7), 8)\n"


@E2E_SKIP
def test_native_compiler_distributes_managed_closure_over_nested_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let offset: list[int32] = [5]
    fn add_offset(value: int32) -> int32:
        return value + offset.get(0)

    let nested: any[all[int32], int32] = any(all(1, 2), 3)
    print(add_offset(nested))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(all(6, 7), 8)\n"


@E2E_SKIP
def test_native_compiler_distributes_generic_local_function_over_nested_junction(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let offset: int32 = 5
    fn show[T](value: T) -> T:
        print(offset)
        return value

    let nested: any[all[int32], int32] = any(all(1, 2), 3)
    print(show[int32](nested))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "5\n5\n5\nany(all(1, 2), 3)\n"
