"""Integers written as text by casts, `to_string` and templates, and read back, as in
docs/examples/01-basics/08-builtins-and-casts.sl."""

import ctypes
import random
import signal
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from src.runtime_sources import OPTIMIZED_RUNTIME, runtime_inputs
from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def _edges(bits: int) -> list[int]:
    """Zero, both limits, and each power of ten with its neighbors, of both signs, in a signed type of `bits` bits."""
    low, high = -(2 ** (bits - 1)), 2 ** (bits - 1) - 1
    near = [sign * (10**power + step) for power in range(19) for step in (-1, 0, 1) for sign in (1, -1)]
    return sorted({0, low, low + 1, high - 1, high, *(value for value in near if low <= value <= high)})


def _random_values(bits: int, count: int) -> list[int]:
    """The same values in each run, with as many short texts as long ones."""
    generator = random.Random(702)
    return [generator.choice((1, -1)) * generator.getrandbits(generator.randrange(1, bits)) for _ in range(count)]


@pytest.fixture(scope="module")
def integer_text(tmp_path_factory: pytest.TempPathFactory) -> Callable[[int, int], tuple[bytes, int, int]]:
    """`sigil_format_i32` and `sigil_format_i64` of the C runtime, called directly: the bytes and the two lengths."""
    library = tmp_path_factory.mktemp("runtime") / "runtime.so"
    # The flags of an optimized build; the programs below have the runtime without them.
    command = ["cc", *OPTIMIZED_RUNTIME, "-shared", "-fPIC", *runtime_inputs(), "-lm", "-o", str(library)]
    subprocess.run(command, check=True, timeout=120)
    runtime = ctypes.CDLL(str(library))

    class Text(ctypes.Structure):
        _fields_ = [("bytes", ctypes.c_void_p), ("byte_length", ctypes.c_uint64), ("scalar_length", ctypes.c_uint64)]

    for bits, ctype in ((32, ctypes.c_int32), (64, ctypes.c_int64)):
        function = getattr(runtime, f"sigil_format_i{bits}")
        function.argtypes, function.restype = [ctype], ctypes.POINTER(Text)
    runtime.sigil_string_release.argtypes = [ctypes.POINTER(Text)]

    def call(bits: int, value: int) -> tuple[bytes, int, int]:
        text = getattr(runtime, f"sigil_format_i{bits}")(value)
        result = text.contents
        found = (ctypes.string_at(result.bytes, result.byte_length), result.byte_length, result.scalar_length)
        runtime.sigil_string_release(text)
        return found

    return call


@pytest.mark.parametrize("bits", [32, 64])
def test_the_runtime_writes_the_decimal_text(
    integer_text: Callable[[int, int], tuple[bytes, int, int]], bits: int
) -> None:
    values = [*_edges(bits), *_random_values(bits, 20000)]
    expected = [(str(value).encode(), len(str(value)), len(str(value))) for value in values]
    wrong = [value for value, text in zip(values, expected, strict=True) if integer_text(bits, value) != text]
    assert wrong == []


def _literal(value: int) -> str:
    # The magnitude of the lowest int64 is no literal.
    return f"({value + 1} - 1)" if value == -(2**63) else str(value)


@pytest.mark.parametrize(("kind", "bits"), [("int32", 32), ("int64", 64)])
def test_every_way_to_text_agrees_and_reads_back(tmp_path: Path, kind: str, bits: int) -> None:
    values = [*_edges(bits), *_random_values(bits, 200)]
    source = f"""fn check(value: {kind}) -> None:
    let text = string(value)
    print(text)
    assert(value.to_string() == text)
    assert(f(value) == `<{{text}}>`)
    assert({kind}(text) == value)
    let parsed = match {kind}.parse(text):
        Ok(read) => read == value
        Err(_) => false
    assert(parsed)

fn f(value: {kind}) -> string:
    return `<{{value}}>`

fn main() -> None:
    let values: list[{kind}] = [{", ".join(map(_literal, values))}]
    for value in values:
        check(value)
"""
    run_with_asan(tmp_path, source, "".join(f"{value}\n" for value in values))


def test_narrow_integers_keep_their_sign(tmp_path: Path) -> None:
    values = [-128, -100, -1, 0, 1, 99, 127, 0, 1, 127, 128, 200, 255]
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    for number in [-128, -100, -1, 0, 1, 99, 127]:
        let value = int8(number)
        print(`{string(value)} {value.to_string()} {value}`)
    for number in [0, 1, 127, 128, 200, 255]:
        let value = byte(number)
        print(`{string(value)} {value.to_string()} {value}`)
""",
        "".join(f"{value} {value} {value}\n" for value in values),
    )


@pytest.mark.parametrize(
    ("kind", "text"),
    [
        ("int32", "2147483648"),
        ("int32", "-2147483649"),
        ("int64", "9223372036854775808"),
        ("int64", "-9223372036854775809"),
    ],
)
def test_text_past_a_limit_is_no_integer(tmp_path: Path, kind: str, text: str) -> None:
    source = f"""fn main() -> None:
    let outcome = match {kind}.parse('{text}'):
        Ok(_) => 'read'
        Err(reason) => reason
    print(outcome)
    print({kind}('{text}'))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == -signal.SIGABRT, result.stdout
    assert result.stdout == f"cannot parse '{text}' as {kind}\n"
    assert result.stderr.startswith(f"cannot parse '{text}' as {kind}\n  --> program.sl:6:")
