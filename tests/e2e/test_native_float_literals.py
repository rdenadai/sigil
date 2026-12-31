"""The precision and the range of float literals, for docs/examples/01-basics/03-primitive-types.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_a_literal_has_the_precision_its_use_expects(tmp_path):
    result = run_program(
        tmp_path,
        """literal s: float64 = $value
literal t: float64 = $value * 1.1

fn quotient(value: float64 = 1 / 3, other: Union[float64, string] = 1 / 3) -> float64:
    print(other == 1.0 / 3.0)
    return value

fn main() -> None:
    let third: float64 = 1.0 / 3.0
    print(float64(3.14))
    print(float64(-3.14))
    print(float64((3.14)))
    print(float64(-1.0 / 3.0))
    print(float64(1 / 3) == third)
    print(quotient() == third)
    print(complex(3.14, -1.0 / 3.0))
    print(3.14 + 2.7i)
    print(3.14s)
    print(-3.14t)
    print(third > 1.0 ? third : 3.14)
    print([third, 2.0 / 3.0])
    print(2.0 / 3.0 in [third, 2.0 / 3.0])
    let either: Union[float64, string] = 3.14
    print(either == 3.14)
    let first: float64 = 0
    let last: float64 = 0
    (first, last) := (3.14, 2.0 / 3.0)
    print(first)
    print(last)
    print(float64(9223372036854775808))
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "3.14",
        "-3.14",
        "3.14",
        "-0.3333333333333333",
        "true",
        "true",
        "true",
        "3.14-0.3333333333333333i",
        "3.14+2.7i",
        "3.14",
        "-3.4540000000000006",
        "3.14",
        "[0.3333333333333333, 0.6666666666666666]",
        "true",
        "true",
        "3.14",
        "0.6666666666666666",
        "9.223372036854776e+18",
    ]


def test_a_literal_equals_a_union_that_holds_it(tmp_path):
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value: Union[float32, string] = 3.14
    print(3.14 == value)
    print(3.14 != value)
    print(2.7 == value)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["true", "false", "false"]


def test_a_chained_comparison_compiles_with_literals_side_by_side(tmp_path):
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value: float64 = 3.0
    print(0.1 <= 0.1 < value)
    print(value > 2.7 > 2.7)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["true", "false"]


def test_arithmetic_that_overflows_gives_infinity(tmp_path):
    result = run_program(
        tmp_path,
        """fn main() -> None:
    print(3e38 * 10.0)
    print(-3e38 * 10.0)
    print(float64(1e308 * 10.0))
    print(float32(float64(1e300)))
    let largest: float64 = 1.7976931348623157e308
    print(largest)
    print(largest * 2)
    let narrow: float32 = 3.4028234663852886e38
    print(narrow + narrow)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["inf", "-inf", "inf", "inf", "1.7976931348623157e+308", "inf", "inf"]


def test_a_piped_quotient_has_the_precision_its_use_expects(tmp_path):
    result = run_program(
        tmp_path,
        """fn same(value: float64) -> float64:
    return value

fn main() -> None:
    let narrow: float32 = 1.0
    print((7 / 3) |> same)
    print((7.0 / 3.0) |> same)
    print((7 / 2) |> _ * narrow)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["2.3333333333333335", "2.3333333333333335", "3.5"]


def test_integer_arithmetic_beyond_int32_is_exact_in_a_floating_type(tmp_path):
    result = run_program(
        tmp_path,
        """fn main() -> None:
    print(float32(5000000007 % 10))
    print(float64(9007199254740993 % 10))
    print(float64(-(9007199254740993 % 10)))
    print(float64((true ? 9007199254740993 : 1) % 10))
    print(complex(9007199254740993 - 9007199254740992))
    let narrow: float32 = 5000000007 % 10
    print(narrow)
    let wide: float64 = 9007199254740992 - 9007199254740993
    print(wide)
    let half: float64 = 9007199254740993 % 10 * 0.5
    print(half)
    let values: list[float64] = [9007199254740993 // 10 % 7]
    print(values)
    let beyond: float64 = 3000000000 * 3000000000 * 3
    print(beyond)
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["7", "3", "-3", "3", "1+0i", "7", "-1", "1.5", "[3]", "2.7e+19"]


def test_a_lambda_uses_its_parameter_defaults(tmp_path):
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let base: int32 = 4
    let third = lambda x: float64 = 1 / 3, y: int64 = base -> float64 => x
    print(third())
    print(third(1.5))
    let size = lambda items: list[int64] = [1, 2], extra: int32 = base + 1 -> int64 => items.len()
    print(size())
    let part = lambda x: Option[float64] = 3.14 -> float64 => x ?? 1.0
    print(part())
    let text = lambda x: string = `a{1}` -> string => `{x}!`
    print(text())
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["0.3333333333333333", "1.5", "2", "3.14", "a1!"]


def test_collection_literals_use_the_common_float_width(tmp_path):
    result = run_program(
        tmp_path,
        """fn main():
    let one: float64 = 1
    let big: float64 = 1e300
    let forward = [one, 1e300]
    let backward = [1e300 / 2.0, one]
    let fixed = ![one, -1e300]
    let values = {'a': one, 'b': 1e300}
    let keys = {one: 1, 1e300: 2}
    let distinct = {1e300, one}
    print(forward.get(1) == big)
    print(backward.get(0) == big / 2.0)
    print(fixed.get(1) == -big)
    print(values.len())
    print(keys.len())
    print(distinct.len())
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["true", "true", "true", "2", "2", "2"]
