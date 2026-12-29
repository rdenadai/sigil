"""Native coverage for docs/examples/01-basics/04-operators.sl."""

import shutil
import subprocess

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program, run_asan, run_program
from tests.verification.solver import needs_z3


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.fixture(params=[False, True], ids=["default", "optimized"])
def optimize(request):
    if request.param and shutil.which("opt") is None:
        pytest.skip("LLVM opt is required")
    return request.param


@pytest.mark.parametrize("bits", [8, 32, 64])
@pytest.mark.parametrize("verify", [False, pytest.param(True, marks=needs_z3)])
def test_constant_floor_division_and_remainder(tmp_path, optimize, bits, verify):
    kind = f"int{bits}"
    limit = 1 << (bits - 1)
    values = range(-128, 128) if bits == 8 else [-limit, 1 - limit, -9, -8, -1, 0, 1, 8, 9, limit - 1]
    divisors = [1, 2, 8, limit // 2, 3, -8]
    functions = []
    calls = []
    for index, divisor in enumerate(divisors):
        functions.append(f"""fn check_{index}(x: {kind}) -> None:
    let q = x
    let r = x
    q //= {divisor}
    r %= {divisor}
    assert q == x // {divisor}
    assert r == x % {divisor}
    assert q == x // {kind}({divisor})
    assert r == x % {kind}({divisor})
    print(`{{q}} {{r}}`)
""")
        calls.append(f"        check_{index}({kind}(text))")
    program = tmp_path / "program.sl"
    program.write_text(
        "\n".join(functions)
        + f"""
fn main() -> None:
    for text in '{" ".join(map(str, values))}'.split(' '):
{"\n".join(calls)}
"""
    )
    options = ["--optimize"] if optimize else []
    if verify:
        options.append("--verify=remove")
    built = compile_program(program, tmp_path, *options)
    assert built.returncode == 0, built.stderr
    result = subprocess.run([tmp_path / "program"], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [f"{x // d} {x % d}" for x in values for d in divisors]


@pytest.mark.parametrize("kind", ["int8", "int32", "int64"])
def test_signed_floor_division_matches_folded_and_compound(tmp_path, optimize, kind):
    operands = [(7, 2), (-7, 2), (7, -2), (-7, -2), (-8, 2), (1, -2), (0, -2)]
    checks = []
    for index, (left, right) in enumerate(operands):
        quotient, remainder = divmod(left, right)
        checks.extend(
            [
                f"    let quotient_{index}: int8 = {left} // {right}",
                f"    let remainder_{index}: int8 = {left} % {right}",
                f"    assert quotient_{index} == int8({quotient})",
                f"    assert remainder_{index} == int8({remainder})",
                f"    check({kind}({left}), {kind}({right}), {kind}(quotient_{index}), {kind}(remainder_{index}))",
            ]
        )
    body = "\n".join(checks)
    source = f"""fn check(left: {kind}, right: {kind}, quotient: {kind}, remainder: {kind}) -> int32:
    assert left // right == quotient
    assert left % right == remainder
    let actual = left
    actual //= right
    assert actual == quotient
    let optional: Option[{kind}] = left
    optional %= right
    assert (optional ?? right) == remainder
    return 0

fn main() -> None:
{body}
"""
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(("kind", "minimum"), [("int8", -128), ("int32", -(2**31)), ("int64", -(2**63))])
def test_minimum_remainder_by_negative_one_is_zero(tmp_path, optimize, kind, minimum):
    literal_kind = "int64" if kind == "int64" else "int32"
    source = f"""fn check(value: {kind}, divisor: {kind}) -> int32:
    assert value % divisor == {kind}(0)
    value %= divisor
    assert value == {kind}(0)
    return 0

fn main() -> None:
    const negative_one: {literal_kind} = -1
    let folded: int8 = {minimum} % negative_one
    assert folded == int8(0)
    check({kind}({minimum}), {kind}(-1))
"""
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(("kind", "minimum"), [("int8", -128), ("int32", -(2**31)), ("int64", -(2**63))])
@pytest.mark.parametrize("operation", ["let result = value // divisor", "value //= divisor", "value /= divisor"])
def test_minimum_division_by_negative_one_traps(tmp_path, optimize, kind, minimum, operation):
    source = f"""fn check(value: {kind}, divisor: {kind}) -> int32:
    {operation}
    return 0

fn main() -> None:
    check({kind}({minimum}), {kind}(-1))
"""
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    assert result.returncode < 0, result.stderr


@pytest.mark.parametrize(("kind", "bits"), [("int8", 8), ("int32", 32), ("int64", 64)])
def test_quotient_and_remainder_of_the_same_values(tmp_path, optimize, kind, bits):
    """LLVM can use one division for both, which must not change either."""
    lowest, highest = -(2 ** (bits - 1)), 2 ** (bits - 1) - 1
    values = [lowest, lowest + 1, -8, -7, -1, 0, 1, 7, 8, highest - 1, highest]
    # A literal has no int64 minimum, so each number is read from its text.
    source = f"""import std.system.env as env

fn both(value: {kind}, divisor: {kind}) -> string:
    let quotient = value // divisor
    let remainder = value % divisor
    let truncated = value
    truncated /= divisor
    return `{{quotient}} {{remainder}} {{truncated}}`

fn main() -> None:
    let arguments = env.args()
    if arguments.len() > 0:
        print(both({kind}(arguments.get(0)), {kind}(arguments.get(1))))
        return
    let values: list[{kind}] = []
    for text in '{" ".join(map(str, values))}'.split(' '):
        values.append({kind}(text))
    for value in values:
        for divisor in values:
            if divisor != 0 and not (divisor == -1 and value == values.get(0)):
                print(both(value, divisor))
"""
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    assert result.returncode == 0, result.stderr
    expected = [
        f"{a // b} {a % b} {abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)}"
        for a in values
        for b in values
        if b != 0 and (a, b) != (lowest, -1)
    ]
    assert result.stdout.splitlines() == expected

    for value, divisor, message in ((5, 0, "division by zero"), (lowest, -1, "")):
        command = [str(tmp_path / "build/program"), str(value), str(divisor)]
        failed = subprocess.run(command, capture_output=True, text=True, check=False, timeout=60)
        assert failed.returncode != 0 and failed.stdout == "" and message in failed.stderr


def test_folded_quotient_cannot_hide_overflow_by_widening(tmp_path, optimize):
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let result: int64 = -2147483648 // -1
""",
        capture_native_output=True,
        optimize=optimize,
    )
    assert result.returncode < 0, result.stderr


def test_integer_slash_preserves_real_and_truncating_assignment(tmp_path, optimize):
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value = -7
    let divisor = 2
    assert value / divisor == -3.5
    value /= divisor
    assert value == -3
""",
        capture_native_output=True,
        optimize=optimize,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("value", [128, 255])
def test_byte_numeric_builtins_use_unsigned_order(tmp_path, optimize, value):
    source = f"""fn check(high: byte, low: byte) -> int32:
    assert abs(high) == high
    assert min(high, low) == low
    assert max(high, low) == high
    let pair = (high, low)
    let single = (high,)
    assert abs(...single) == high
    assert min(...pair) == low
    assert max(...pair) == high
    return 0

fn main() -> None:
    check(byte({value}), byte(1))
"""
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    assert result.returncode == 0, result.stderr


def test_byte_compound_division_and_shifts(tmp_path, optimize):
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let quotient = byte(255)
    let remainder = byte(255)
    let truncated = byte(255)
    let divisor = byte(2)
    assert quotient // 2 == 127
    assert remainder % 2 == 1
    assert quotient // divisor == 127
    assert remainder % divisor == 1
    assert truncated / divisor == 127.5
    quotient //= divisor
    remainder %= divisor
    let wide_divisor: int64 = 2
    truncated /= wide_divisor
    assert quotient == byte(127)
    assert remainder == byte(1)
    assert truncated == byte(127)
    remainder <<= 7
    assert remainder == byte(128)
    remainder >>= byte(7)
    assert remainder == byte(1)
""",
        capture_native_output=True,
        optimize=optimize,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(("kind", "width"), [("int8", 8), ("int32", 32), ("int64", 64)])
def test_signed_compound_right_shift_matches_logical_binary_shift(tmp_path, optimize, kind, width):
    maximum = (1 << (width - 1)) - 1
    source = f"""fn check(value: {kind}, count: {kind}, expected: {kind}) -> int32:
    assert value >> count == expected
    value >>= count
    assert value == expected
    return 0

fn main() -> None:
    check({kind}(-4), {kind}(1), {kind}({maximum - 1}))
    check({kind}(-4), {kind}({width - 1}), {kind}(1))
"""
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    assert result.returncode == 0, result.stderr


def test_byte_compound_shifts_accept_counts_through_31(tmp_path, optimize):
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let value = byte(255)
    let count = byte(8)
    assert value >> count == 0
    value >>= count
    assert value == byte(0)
    value <<= count
    assert value == byte(0)
    value := byte(255)
    value >>= byte(31)
    assert value == byte(0)
""",
        capture_native_output=True,
        optimize=optimize,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(("value", "count"), [(2, 7), (1, 8)])
def test_byte_compound_left_shift_traps_if_promoted_result_does_not_fit(tmp_path, optimize, value, count):
    result = run_program(
        tmp_path,
        f"""fn main() -> None:
    let value = byte({value})
    let count = byte({count})
    assert value << count == 256
    value <<= count
""",
        capture_native_output=True,
        optimize=optimize,
    )
    assert result.returncode < 0, result.stderr


@pytest.mark.parametrize(
    ("kind", "count_kind", "count"), [("byte", "byte", 32), ("byte", "int64", 256), ("int32", "int32", -1)]
)
@pytest.mark.parametrize("operator", ["<<=", ">>="])
def test_compound_shift_checks_count_before_narrowing(tmp_path, optimize, kind, count_kind, count, operator):
    source = f"""fn check(value: {kind}, count: {count_kind}) -> int32:
    value {operator} count
    return 0

fn main() -> None:
    check({kind}(1), {count_kind}({count}))
"""
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    assert result.returncode < 0, result.stderr


@pytest.mark.parametrize("kind", ["float32", "float64"])
def test_float_quotient_remainder_and_power(tmp_path, optimize, kind):
    source = f"""fn check(value: {kind}, divisor: {kind}, zero: {kind}) -> int32:
    assert value / divisor == {kind}(-3.75)
    assert value // divisor == {kind}(-4.0)
    assert value % divisor == {kind}(0.5)
    assert -value % -divisor == {kind}(-0.5)
    assert value % -divisor == {kind}(-1.5)
    assert divisor ** {kind}(-2.0) == {kind}(0.25)
    assert {kind}(9.0) ** {kind}(0.5) == {kind}(3.0)
    let undefined = value % zero
    assert not (undefined == undefined)
    let infinite = -value // zero
    assert infinite > {kind}(1000.0)
    let optional: Option[{kind}] = value
    optional %= divisor
    assert (optional ?? divisor) == {kind}(0.5)
    value //= divisor
    assert value == {kind}(-4.0)
    return 0

fn main() -> None:
    check({kind}(-7.5), {kind}(2.0), {kind}(0.0))
"""
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    assert result.returncode == 0, result.stderr


def test_float_operators_distribute_over_junctions(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let values: all[float64] = all(-5.0, -9.0)
    let two: float64 = 2.0
    let one: float64 = 1.0
    assert values % two == one
    assert values // two < one
    assert values ** two > two
""",
        "",
    )


def test_numeric_literals_take_the_other_operand_type(tmp_path, optimize):
    source = """fn main() -> None:
    let wide: int64 = 7
    wide += 2
    wide %= 4
    print(wide + 2)
    print(2 * wide)
    print(wide == 1)
    print(0 < wide < 1_000)
    print(wide << 2)
    let small: int8 = 7
    print(small + -128)
    small -= 8
    print(small)
    let real: float64 = 7.5
    real %= 2
    print(real * -0.5)
    print(real + 2)
    print(2 + 3.5)
    print(3_000_000_000 + 1)
"""
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "3", "2", "true", "true", "4", "-121", "-1", "-0.75", "3.5", "5.5", "3000000001"
    ]  # fmt: skip


def test_literal_choices_take_the_other_operand_type(tmp_path, optimize):
    source = """fn check(t: float64, x: float64, n: int64):
    assert (t >= 0.0 ? 1.0 : -1.0) / x == t / x
    let scaled = x * match n:
        1 if t > 0.0 => 1.0000000000000002
        _ => -1
    assert scaled == (n == 1 ? x * 1.0000000000000002 : -x)
    assert (t > 0.0 ? 0 : -2) < n < 2
    assert [n] == [t > 0.0 ? 1 : -1]
    assert any(n, n) == (t > 0.0 ? 1 : -1)
    let small: int8 = 0
    small += (t > 0.0 ? -128 : 127)
    print(small)
    print(n + (t > 0.0 ? 1 : -1))

fn main():
    check(1.0, 3.0, 1)
    check(-1.0, 3.0, -1)
"""
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["-128", "2", "127", "-2"]


def test_power_assignment_updates_every_numeric_target(tmp_path):
    source = """fn main() -> None:
    let wide: int64 = 3
    wide **= 3
    let small: int8 = 2
    small **= 6
    let real: float64 = 1.5
    real **= 2
    let single: float32 = 4.0
    single **= 0.5
    let low: byte = b'\\x03'
    low **= 5
    let maybe: Option[int32] = 3
    maybe **= 2
    print(wide)
    print(small)
    print(real)
    print(single)
    print(low)
    print(maybe ?? 0)
"""
    run_asan(tmp_path, source, "27\n64\n2.25\n2\n243\n9\n")


@pytest.mark.parametrize(
    ("declaration", "exponent"),
    [("let value: int32 = 7", "-1"), ("let value: int8 = 2", "7"), ("let value: byte = b'\\x10'", "2")],
    ids=["negative-exponent", "int8-overflow", "byte-overflow"],
)
def test_power_assignment_traps_when_the_result_cannot_be_stored(tmp_path, declaration, exponent):
    source = f"""fn main() -> None:
    {declaration}
    value **= {exponent}
    print(value)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode < 0, result.stderr
    assert result.stdout == ""


def test_a_sum_of_hundreds_of_terms(tmp_path):
    terms = " + ".join(["n"] * 700)
    result = run_program(tmp_path, f"fn main() -> None:\n    let n = 2\n    print({terms})\n")
    assert result.stdout == "1400\n"
