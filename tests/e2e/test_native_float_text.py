"""Floats read from text and written as text, as in docs/examples/01-basics/08-builtins-and-casts.sl."""

import locale
import signal
from pathlib import Path

import pytest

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
    assert result.stderr == f"cannot parse '{text}' as {target}\n"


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


def test_float_text_ignores_the_locale_of_c_code(tmp_path: Path) -> None:
    # int64 stands for the returned pointer, which a call that takes a string cannot return.
    start = f"""extern 'C' fn setlocale(category: int32, name: string) -> int64

fn main() -> None:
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
    assert result.stderr == "cannot parse '1,5' as float64\n"
