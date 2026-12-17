from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_rejects_different_junction_member_method_defaults(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class First:
    pub fn value(self, amount: int32 = 1) -> int32:
        return amount

class Second:
    pub fn value(self, amount: int32 = 2) -> int32:
        return amount

fn main() -> None:
    let values: any[First, Second] = any(First(), Second())
    print(values.value())
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Junction methods require identical defaults for omitted arguments" in result.stderr


@E2E_SKIP
def test_native_compiler_dispatches_many_junction_method_cases(tmp_path: Path) -> None:
    classes = "\n\n".join(
        f"class Item{index}:\n    pub fn value(self) -> int32:\n        return {index}" for index in range(1, 9)
    )
    items = ", ".join(f"Item{index}()" for index in range(1, 9))
    result = run_program(
        tmp_path,
        f"""protocol Value:
    fn value(self) -> int32

{classes}

fn main() -> None:
    let values: any[Value] = any({items})
    print(values.value())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2, 3, 4, 5, 6, 7, 8)\n"


@E2E_SKIP
def test_native_compiler_dispatches_distinct_junction_method_signatures(tmp_path: Path) -> None:
    classes = "\n\n".join(
        f"class Item{index}:\n    pub fn value(self) -> int32:\n        return {index}" for index in range(1, 9)
    )
    types = ", ".join(f"Item{index}" for index in range(1, 9))
    items = ", ".join(f"Item{index}()" for index in range(1, 9))
    result = run_program(
        tmp_path,
        f"""{classes}

fn main() -> None:
    let values: any[{types}] = any({items})
    print(values.value())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2, 3, 4, 5, 6, 7, 8)\n"


@E2E_SKIP
def test_native_compiler_calls_methods_through_junction_member_fields(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn current(self) -> int32:
        return 7

class Box:
    pub counter: Counter = Counter()

fn main() -> None:
    let boxes: any[Box] = any(Box(), Box())
    print(boxes.counter.current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(7, 7)\n"


@E2E_SKIP
def test_native_compiler_rejects_receiver_dependent_junction_method_defaults(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class First:
    value: int32 = 0

    fn new(value: int32):
        self.value := value

    pub fn read(self, amount: int32 = self.value) -> int32:
        return amount

class Second:
    value: int32 = 0

    fn new(value: int32):
        self.value := value

    pub fn read(self, amount: int32 = self.value) -> int32:
        return amount

fn main() -> None:
    let values: any[First, Second] = any(First(1), Second(2))
    print(values.read())
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Junction methods cannot use receiver-dependent defaults" in result.stderr


@E2E_SKIP
def test_native_compiler_binds_named_arguments_per_junction_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class First:
    pub fn combine(self, a: int32, b: int32) -> int32:
        return a * 10 + b

class Second:
    pub fn combine(self, b: int32, a: int32) -> int32:
        return a * 10 + b

fn main() -> None:
    let values: any[First, Second] = any(First(), Second())
    print(values.combine(a=1, b=2))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(12, 12)\n"


@E2E_SKIP
def test_native_compiler_rejects_parameter_dependent_default_in_junction_method(
    tmp_path: Path,
) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn add(self, left: int32, right: int32 = left + 1) -> int32:
        return left + right

fn main() -> None:
    let counters: any[Counter] = any(Counter(), Counter())
    let values: any[int32] = counters.add(1)
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Junction methods cannot use parameter-dependent defaults" in result.stderr


@E2E_SKIP
def test_native_compiler_distributes_junction_argument_to_scalar_receiver_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub fn add(self, amount: int32) -> int32:
        return amount + 1

fn main() -> None:
    let counter: Counter = Counter()
    let values: any[int32] = counter.add(any(1, 2))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2, 3)\n"


@E2E_SKIP
def test_native_compiler_snapshots_method_receiver_before_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self, replacements: any[Counter]) -> int32:
        return self.value

fn main() -> None:
    let counters: any[Counter] = any(Counter(1), Counter(2))
    let values: any[int32] = counters.current((counters := any(Counter(10), Counter(20))))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_rejects_receiver_default_in_distributed_scalar_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    pub fn add(self, amount: int32, offset: int32 = self.value) -> int32:
        return amount + offset

fn main() -> None:
    let counter: Counter = Counter()
    let values: any[int32] = counter.add(any(1, 2))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Distributed method calls cannot use receiver-dependent defaults" in result.stderr


@E2E_SKIP
def test_native_compiler_evaluates_default_once_for_empty_distribution(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn default_value() -> int32:
    print('default')
    return 1

fn use(value: int32, extra: int32 = default_value()) -> int32:
    return value + extra

class Counter:
    pub fn use_default(self, extra: int32 = default_value()) -> int32:
        return extra

fn main() -> None:
    let values: any[int32] = any()
    let function_result: any[int32] = use(values)
    let counters: any[Counter] = any()
    let method_result: any[int32] = counters.use_default()
    print(function_result)
    print(method_result)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "default\ndefault\nany()\nany()\n"


@E2E_SKIP
def test_native_compiler_cleans_scalar_temporary_receiver_only_in_taken_branch(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Box:
    pub value: int32 = 7

fn main() -> None:
    let value: int32 = false ? Box().value : 0
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n"


@E2E_SKIP
def test_native_compiler_distributes_member_calls_over_junction_receivers(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

fn main() -> None:
    let counters: any[Counter] = any(Counter(1), Counter(2))
    let values: any[int32] = counters.current()
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_dispatches_methods_on_temporary_junctions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

fn main() -> None:
    let values: any[int32] = any(Counter(1), Counter(2)).current()
    print(values)
    print(any(Counter(3), Counter(4))[1].current())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\nany(4)\n"


@E2E_SKIP
def test_native_compiler_dispatches_methods_on_junction_returning_calls(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn current(self) -> int32:
        return self.value

fn make_counters() -> any[Counter]:
    return any(Counter(1), Counter(2))

fn main() -> None:
    let values: any[int32] = make_counters().current()
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(1, 2)\n"


@E2E_SKIP
def test_native_compiler_preserves_virtual_dispatch_for_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    pub fn value(self) -> int32:
        return 1

class Derived(Base):
    override pub fn value(self) -> int32:
        return 2

fn main() -> None:
    let values: any[Base] = any(Derived())
    print(values.value())
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2)\n"


@E2E_SKIP
def test_native_compiler_passes_scalar_arguments_to_distributed_member_calls(tmp_path: Path) -> None:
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
    let counters: any[Counter] = any(Counter(1), Counter(2))
    let values: any[int32] = counters.add(10)
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11, 12)\n"


@E2E_SKIP
def test_native_compiler_distributes_junction_arguments_to_member_calls(tmp_path: Path) -> None:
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
    let counters: any[Counter] = any(Counter(1), Counter(2))
    let values: any[int32] = counters.add(any(10, 20))
    print(values)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(11, 21, 12, 22)\n"


@E2E_SKIP
def test_native_compiler_runs_void_methods_for_each_junction_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

    pub fn increment(self, amount: int32) -> None:
        self.value := self.value + amount
        return None

fn main() -> None:
    let counters: any[Counter] = any(Counter(1), Counter(2))
    counters.increment(1)
    print(counters.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2, 3)\n"
