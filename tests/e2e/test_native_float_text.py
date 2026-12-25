"""Floats read from text and written as text, as in docs/examples/01-basics/08-builtins-and-casts.sl."""

import ctypes
import locale
import math
import random
import re
import signal
import struct
import subprocess
from collections.abc import Callable
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pytest

from src.runtime_sources import runtime_inputs
from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_subnormal_text_is_read(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> None:
    print(float64('5e-324'))
    print(float64('-5e-324'))
    print(float64('2.2250738585072011e-308'))
    print(float32('1e-45'))
    print(float32('-1.1754942e-38'))
    print(float64('0e-999'))
    print(float64('-0.000e-999'))
    print(float32('0e-999'))
    print(float64('inf'))
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "5e-324\n-5e-324\n2.225073858507201e-308\n1e-45\n-1.1754942e-38\n0\n-0\n0\ninf\n"


@pytest.mark.parametrize(
    ("target", "text"),
    [
        ("float64", "1e309"),
        ("float64", "-1e309"),
        ("float64", "1e-999"),
        ("float64", "2e-324"),
        ("float32", "3.5e38"),
        ("float32", "-1e300"),
        ("float32", "1e-46"),
    ],
)
def test_text_out_of_the_float_range_aborts(tmp_path: Path, target: str, text: str) -> None:
    result = run_program(tmp_path, f"fn main() -> None:\n    print({target}('{text}'))\n", capture_native_output=True)
    assert result.returncode == -signal.SIGABRT, result.stdout
    assert result.stderr == f"cannot parse '{text}' as {target}\n  --> program.sl:2:11\n"


def test_float32_text_is_rounded_once(tmp_path: Path) -> None:
    # Just above the middle of 1 and the next float32; as a float64 it is the middle, which rounds down to 1.
    result = run_program(
        tmp_path,
        "fn main() -> None:\n    print(float32('1.000000059604644775390626'))\n",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1.0000001\n"


def _comma_locale() -> str:
    """The name of an installed locale whose decimal point is a comma."""
    previous = locale.setlocale(locale.LC_NUMERIC)
    try:
        for name in ("de_DE.UTF-8", "fr_FR.UTF-8", "pt_BR.UTF-8", "pt_PT.UTF-8", "es_ES.UTF-8", "it_IT.UTF-8"):
            try:
                locale.setlocale(locale.LC_NUMERIC, name)
            except locale.Error:
                continue
            if locale.localeconv()["decimal_point"] == ",":
                return name
    finally:
        locale.setlocale(locale.LC_NUMERIC, previous)
    pytest.skip("no locale with a decimal comma is installed")


def test_nan_has_no_sign(tmp_path: Path) -> None:
    # The hardware gives a negative NaN for 0 / 0, and the compiler a positive one.
    source = """
fn divide(a: float64, b: float64) -> float64:
    return a / b

fn main() -> None:
    let value = divide(0.0, 0.0)
    print(value)
    print(-value)
    print([value])
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.stdout == "nan\nnan\n[nan]\n", result.stderr


def test_float_text_ignores_the_locale_of_c_code(tmp_path: Path) -> None:
    # int64 stands for the returned pointer, which a call that takes a string cannot return.
    start = f"""extern 'C' fn setlocale(category: int32, name: string) -> int64

fn main() -> None:
    unsafe:
        assert(setlocale({locale.LC_ALL}, '{_comma_locale()}') != 0)
"""
    result = run_program(
        tmp_path,
        start + "    print(float64('1234.5'))\n    print(float32('0.25'))\n    print(1.5e+30)\n",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1234.5\n0.25\n1.5e+30\n"

    result = run_program(tmp_path, start + "    print(float64('1,5'))\n", capture_native_output=True)
    assert result.returncode == -signal.SIGABRT, result.stdout
    assert result.stderr == "cannot parse '1,5' as float64\n  --> program.sl:5:11\n"


@pytest.fixture(scope="module")
def float_text(tmp_path_factory: pytest.TempPathFactory) -> Callable[[float, bool], str]:
    """`sigil_float_text` of the C runtime, called directly."""
    library = tmp_path_factory.mktemp("runtime") / "runtime.so"
    subprocess.run(["cc", "-shared", "-fPIC", *runtime_inputs(), "-lm", "-o", str(library)], check=True, timeout=120)
    function = ctypes.CDLL(str(library)).sigil_float_text
    function.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_int]

    def call(value: float, is_float32: bool) -> str:
        buffer = ctypes.create_string_buffer(32)
        assert function(buffer, value, is_float32) == len(buffer.value)
        return buffer.value.decode()

    return call


def _float64(bits: int) -> float:
    return struct.unpack("<d", struct.pack("<Q", bits))[0]


def _float32(bits: int) -> float:
    return struct.unpack("<f", struct.pack("<I", bits))[0]


def _layout(shortest: Decimal) -> str:
    """The text of `%g` with every digit of `shortest`, and a precision of at least 6."""
    precision = max(6, len(shortest.normalize().as_tuple().digits))
    text = f"{shortest:.{precision - 1}e}"
    digits, exponent = text.split("e")
    if -4 <= int(exponent) < precision:
        text = f"{shortest:.{precision - 1 - int(exponent)}f}"
        return text.rstrip("0").rstrip(".") if "." in text else text
    return f"{digits.rstrip('0').rstrip('.')}e{int(exponent):+03d}"


def _shortest_float32(bits: int) -> Decimal:
    """The shortest decimal between the middles to the two neighbors of a float32, from exact fractions."""
    value = Fraction(_float32(bits))
    low = (Fraction(_float32(bits - 1)) + value) / 2
    high = (
        value
        + (value - Fraction(_float32(bits - 1)) if bits == 0x7F7FFFFF else Fraction(_float32(bits + 1)) - value) / 2
    )
    for power in range(39, -60, -1):
        unit = Fraction(10) ** power
        below = value // unit
        inside = [
            count
            for count in (below, below + 1)
            if low < count * unit < high or (bits % 2 == 0 and count * unit in (low, high))
        ]
        if inside:
            count = min(inside, key=lambda count: (abs(count * unit - value), count % 2))
            return Decimal(count).scaleb(power)
    raise AssertionError(bits)


# At a power of two the interval that reads back is uneven, and 1e23 lies exactly on the end of its interval.
def test_float64_text_on_hard_values(float_text: Callable[[float, bool], str]) -> None:
    generator = random.Random(235)
    values = [math.ldexp(1.0, exponent) for exponent in range(-1074, 1024)]
    values += [float(f"{digits}e{exponent}") for exponent in range(-324, 309) for digits in (1, 5, 9)]
    values += [9007199254740993.0, 1e23, 5e-324, 1.7976931348623157e308, 2.2250738585072014e-308, 1.5]
    values += [near for value in values for near in (math.nextafter(value, 0.0), math.nextafter(value, 1e308))]
    values += [_float64(generator.getrandbits(52)) for _ in range(5000)]
    values += [_float64(generator.getrandbits(64)) for _ in range(50000)]
    values = [value for value in values if value != 0.0 and math.isfinite(value)]
    wrong = [value for value in values if float_text(value, False) != _layout(Decimal(repr(value)))]
    assert wrong == []
    assert [float_text(value, False) for value in (0.0, -0.0, math.inf, -math.inf)] == ["0", "-0", "inf", "-inf"]


def test_float32_text_on_hard_values(float_text: Callable[[float, bool], str]) -> None:
    generator = random.Random(235)
    patterns = [exponent << 23 for exponent in range(1, 255)] + [1 << bit for bit in range(23)]
    patterns += [bits + step for bits in patterns for step in (-1, 1) if bits + step > 0]
    patterns += [0x7F7FFFFF, *(generator.randrange(1, 0x7F800000) for _ in range(3000))]
    wrong = [bits for bits in patterns if float_text(_float32(bits), True) != _layout(_shortest_float32(bits))]
    assert wrong == []


def test_powers_of_ten_in_the_float_digits_table() -> None:
    def leading_bits(power: int, size: int) -> int:
        value = Fraction(10) ** power
        exponent = value.numerator.bit_length() - value.denominator.bit_length()
        if value < Fraction(2) ** exponent:
            exponent -= 1
        return math.floor(value * Fraction(2) ** (size - 1 - exponent))

    [source] = [Path(path) for path in runtime_inputs() if path.endswith("float_digits.c")]
    tables = re.findall(r"POWERS\[\d+\](?:\[3\])? = \{\n(.*?)\n\};", source.read_text(), re.DOTALL)
    large, small = ([int(word, 16) for word in re.findall(r"0x[0-9a-f]{16}", table)] for table in tables)
    assert small == [leading_bits(power, 64) for power in range(27)]
    joined = [high << 128 | middle << 64 | low for high, middle, low in zip(*[iter(large)] * 3, strict=True)]
    assert joined == [leading_bits(power, 192) for power in range(-297, 325, 27)]
