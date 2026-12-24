from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_compounds_junction_fields_per_member(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

fn amount() -> int32:
    print('rhs')
    return 3

fn main() -> None:
    let counters: any[Counter] = any(Counter(1), Counter(2))
    counters.value += amount()
    print(counters.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "rhs\nany(4, 5)\n"


@E2E_SKIP
def test_native_compiler_returns_compound_junction_field_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

fn main() -> None:
    let counters: any[Counter] = any(Counter(1), Counter(2))
    let amount: int32 = 3
    let updated: any[int32] = (counters.value += amount)
    print(updated)
    print(counters.value += 1)
    print(counters.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(4, 5)\nany(5, 6)\nany(5, 6)\n"


@E2E_SKIP
def test_native_compiler_rejects_incompatible_heterogeneous_compounds(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class CountInt:
    pub value: int32 = 1

class CountFloat:
    pub value: float64 = 1.5

fn main() -> None:
    let counters: any[CountInt, CountFloat] = any(CountInt(), CountFloat())
    print(counters.value += 1)
    print(counters.value)
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Cannot perform operation '+' between float64 and int32" in result.stderr


@E2E_SKIP
def test_native_compiler_compounds_nested_junction_fields(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Inner:
    pub value: int32 = 0

    fn new(value: int32) -> Inner:
        self.value := value
        return self

class Box:
    pub inner: Inner = Inner(0)

    fn new(value: int32) -> Box:
        self.inner := Inner(value)
        return self

fn main() -> None:
    let boxes: any[Box] = any(Box(1), Box(2))
    let updated: any[int32] = boxes.inner.value += 1
    print(updated)
    print(boxes.inner.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(2, 3)\nany(2, 3)\n"


@E2E_SKIP
def test_native_compiler_compound_result_uses_receiver_before_rhs_reassignment(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

let counters: any[Counter] = any(Counter(1), Counter(2))

fn replace() -> int32:
    counters := any(Counter(10))
    return 3

fn main() -> None:
    let original: any[Counter] = counters
    let updated: any[int32] = (counters.value += replace())
    print(updated)
    print(original.value)
    print(counters.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(4, 5)\nany(4, 5)\nany(10)\n"


@E2E_SKIP
def test_native_compiler_compound_snapshots_field_value_before_rhs_mutation(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

let counters: any[Counter] = any(Counter(1))

fn reset() -> int32:
    print('rhs')
    counters.value := 10
    return 3

fn main() -> None:
    let updated: any[int32] = (counters.value += reset())
    print(updated)
    print(counters.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "rhs\nany(4)\nany(4)\n"


@E2E_SKIP
def test_native_compiler_checks_byte_overflow_in_junction_field_compound(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Meter:
    pub value: byte = byte(255)

fn main() -> None:
    let meters: any[Meter] = any(Meter())
    meters.value += byte(1)
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert result.stderr == "Runtime error: integer overflow\n  --> program.sl:6:18\n"


@E2E_SKIP
def test_native_compiler_shifts_byte_junction_field_unsigned(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Meter:
    pub value: byte = byte(128)

fn main() -> None:
    let meters: any[Meter] = any(Meter(), Meter())
    meters.value >>= byte(1)
    print(meters.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(64, 64)\n"


@E2E_SKIP
def test_native_compiler_compounds_option_payloads_in_junction_fields(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Meter:
    pub value: Option[int32]

    fn new(value: int32) -> Meter:
        self.value = value
        return self

fn main() -> None:
    let meters: any[Meter] = any(Meter(1), Meter(2))
    let updated: any[Option[int32]] = (meters.value += 1)
    let expected: Option[int32] = 2
    print(updated == expected)
    print(meters.value == expected)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "any(true, false)\nany(true, false)\n"


@E2E_SKIP
def test_native_compiler_traps_compound_option_none_in_junction_field(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Meter:
    pub value: Option[int32]

fn main() -> None:
    let meters: any[Meter] = any(Meter())
    meters.value += 1
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert result.stderr == "Runtime error: compound assignment to None\n  --> program.sl:6:18\n"


@E2E_SKIP
def test_native_compiler_compounds_fields_through_nested_junction_receivers(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

fn amount() -> int32:
    print('rhs')
    return 2

fn main() -> None:
    let nested: any[all[Counter], Counter] = any(all(Counter(1), Counter(2)), Counter(3))
    let updated: any[all[int32], int32] = (nested.value += amount())
    print(updated)
    print(nested.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "rhs\nany(all(3, 4), 5)\nany(all(3, 4), 5)\n"


@E2E_SKIP
def test_native_compiler_raises_junction_fields_in_place(tmp_path: Path) -> None:
    # Covers docs/examples/03-advanced/18-junctions.sl: a literal takes the field type every member shares.
    result = run_program(
        tmp_path,
        """class Counter:
    pub value: int32 = 0

    fn new(value: int32) -> Counter:
        self.value := value
        return self

class Ratio:
    pub value: float64 = 1.5

class Box:
    pub inner: Counter = Counter(3)

fn main() -> None:
    let counters: any[Counter] = any(Counter(2), Counter(3))
    print(counters.value **= 3)
    let ratios: all[Ratio] = all(Ratio(), Ratio())
    ratios.value **= 2
    ratios.value += 1
    print(ratios.value)
    let boxes: any[Box] = any(Box())
    boxes.inner.value **= 2
    print(boxes.inner.value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["any(8, 27)", "all(3.25, 3.25)", "any(9)"]
