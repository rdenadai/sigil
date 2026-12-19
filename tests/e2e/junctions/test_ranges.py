from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program


pytestmark = [pytest.mark.e2e]


@E2E_SKIP
def test_native_compiler_stores_range_values_and_junction_members(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    for item in range(2):
        print(item)
    let stored = 1..=3
    for item in stored:
        print(item)
    let called = range(4, 6)
    for item in called:
        print(item)
    let ranges = any(1..3, 3..5)
    print(ranges == ranges)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "0\n1\n1\n2\n3\n4\n5\nany(true, false, false, true)\n"


@E2E_SKIP
def test_native_compiler_returns_inclusive_range_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make() -> range[int32]:
    return 1..=3

fn checksum(span: range[int32]) -> int32:
    let total: int32 = 0
    for item in span:
        total := total * 10 + item
    return total

fn main() -> None:
    let stored: range[int32] = make()
    for item in stored:
        print(item)
    let values: any[range[int32]] = any(stored)
    print(checksum(values))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n3\nany(123)\n"


@E2E_SKIP
def test_native_compiler_stores_small_integer_range_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn signed_range() -> range[int8]:
    return int8(1)..=int8(3)

fn unsigned_range() -> range[byte]:
    return byte(1)..=byte(3)

fn checksum_signed(span: range[int8]) -> int32:
    let total: int32 = 0
    for item in span:
        total := total * 10 + int32(item)
    return total

fn checksum_unsigned(span: range[byte]) -> int32:
    let total: int32 = 0
    for item in span:
        total := total * 10 + int32(item)
    return total

fn main() -> None:
    let signed: range[int8] = signed_range()
    for value in signed:
        print(value)
    let signed_cursor: Iterator[int8] = iter(signed)
    print(next(signed_cursor) == Ok(int8(1)))
    let signed_junction: any[range[int8]] = any(signed)
    print(checksum_signed(signed_junction))
    let unsigned: range[byte] = unsigned_range()
    for value in unsigned:
        print(value)
    let unsigned_cursor: Iterator[byte] = iter(unsigned)
    print(next(unsigned_cursor) == Ok(byte(1)))
    let unsigned_junction: any[range[byte]] = any(unsigned)
    print(checksum_unsigned(unsigned_junction))
    let high_bytes: range[byte] = byte(254)..=byte(255)
    for value in high_bytes:
        print(value)
    let high_cursor: Iterator[byte] = iter(high_bytes)
    print(next(high_cursor) == Ok(byte(254)))
    for value in byte(255)..=byte(255):
        print(value)
    for value in byte(255)..=byte(254):
        print(value)
    let direct_byte_cursor: Iterator[byte] = iter(byte(255)..=byte(254))
    print(next(direct_byte_cursor) == Ok(byte(255)))
    let low_signed: range[int8] = (int8(-127) - int8(1))..=int8(-127)
    for value in low_signed:
        print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert (
        result.stdout
        == "1\n2\n3\ntrue\nany(123)\n1\n2\n3\ntrue\nany(123)\n254\n255\ntrue\n255\n255\n254\ntrue\n-128\n-127\n"
    )


@E2E_SKIP
def test_native_compiler_stores_int64_range_values(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make() -> range[int64]:
    let lower: int64 = int64(2147483647) + int64(1)
    return lower..=lower + int64(2)

fn total(span: range[int64]) -> int64:
    let sum: int64 = int64(0)
    for item in span:
        sum += item
    return sum

fn main() -> None:
    let stored: range[int64] = make()
    for item in stored:
        print(item)
    let cursor: Iterator[int64] = iter(stored)
    let first: Result[Option[int64], PipelineError] = next(cursor)
    let expected: Result[Option[int64], PipelineError] = Ok(int64(2147483647) + int64(1))
    print(first == expected)
    let ranges: any[range[int64]] = any(stored)
    print(total(ranges))
    let descending: range[int64] = int64(-2147483647)..=int64(-2147483647) - int64(2)
    for item in descending:
        print(item)
    let reverse_cursor: Iterator[int64] = iter(descending)
    print(next(reverse_cursor) == Ok(int64(-2147483647)))
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert (
        result.stdout
        == "2147483648\n2147483649\n2147483650\ntrue\nany(6442450947)\n-2147483647\n-2147483648\n-2147483649\ntrue\n"
    )


@E2E_SKIP
def test_native_compiler_exhausts_int64_ranges_at_integer_limits(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let upper: int64 = ((int64(1) << int64(62)) - int64(1)) * int64(2) + int64(1)
    let lower: int64 = -upper - int64(1)
    let ascending: range[int64] = (upper - int64(1))..=upper
    let descending: range[int64] = (lower + int64(1))..=lower
    for value in ascending:
        print(value)
    for value in descending:
        print(value)
    let done: Result[Option[int64], PipelineError] = Ok(None)
    let up: Iterator[int64] = iter(ascending)
    print(next(up) == Ok(upper - int64(1)))
    print(next(up) == Ok(upper))
    print(next(up) == done)
    let down: Iterator[int64] = iter(descending)
    print(next(down) == Ok(lower + int64(1)))
    print(next(down) == Ok(lower))
    print(next(down) == done)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "9223372036854775806\n9223372036854775807\n-9223372036854775807\n-9223372036854775808\n"
        "true\ntrue\ntrue\ntrue\ntrue\ntrue\n"
    )
