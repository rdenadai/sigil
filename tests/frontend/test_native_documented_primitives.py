"""Run operator and text programs through the standalone LLVM backend."""

import subprocess
from pathlib import Path

import pytest

from src import main as compiler
from src.cli.toolchain import LinkOptions

EXAMPLES = Path(__file__).resolve().parents[2] / "docs" / "examples" / "01-basics"


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("example", "expected"),
    [
        ("04-operators.sl", "5\n5000000001\n2\n4\n5\n3.5\n-4\n1\ntrue\ntrue\ntrue\ntrue\n"),
        (
            "05d-text-operations.sl",
            "olá, mundo\nOLÁ, MUNDO\nSTRASSE\nOlá\nMundo\ntext/html\n"
            "tea.....  3.50\ncoffee.. 12.25\n--------------\n2\ntrue true É\n3\n",
        ),
    ],
)
def test_native_documented_primitives(native_codegen: Path, tmp_path: Path, example: str, expected: str) -> None:
    obj = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "compile-object", EXAMPLES / example, obj], text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")
    executable = tmp_path / "program"
    assert compiler.link_program(obj, executable, tmp_path, LinkOptions(), sanitize=True)
    execution = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    assert (execution.returncode, execution.stdout, execution.stderr) == (0, expected, "")


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("result", "stdout", "diagnostic"),
    [
        ("divide(-13, 4)", "-3\n", ""),
        ("divide(-2147483648, -1)", "", "integer overflow"),
        ("divide_byte(256)", "0\n", ""),
        ("divide_byte(-1)", "", "integer overflow"),
        ("divide_small()", "0\n", ""),
        ("power(2147483647, 1)", "2147483647\n", ""),
        ("power(10, 0)", "1\n", ""),
        ("power(-2, 31)", "-2147483648\n", ""),
        ("power(2, 31)", "", "integer overflow"),
        ("power(2, -1)", "", "integer power with a negative exponent"),
        ("2.0 ** 3.0", "8\n", ""),
    ],
)
def test_native_division_assignment_and_power(
    native_codegen: Path, tmp_path: Path, result: str, stdout: str, diagnostic: str
) -> None:
    source = f"""fn divide(value: int32, by: int32) -> int32:
    let number = value
    number /= by
    return number

fn power(base: int32, exponent: int32) -> int32:
    let number = base
    number **= exponent
    return number

fn divide_byte(by: int32) -> int32:
    let number = byte(255)
    number /= by
    return int32(number)

fn divide_small() -> int32:
    let number: int8 = -120
    number /= byte(255)
    return int32(number)

fn main():
    print({result})
"""
    obj = tmp_path / "program.o"
    build = subprocess.run(
        [native_codegen, "emit-object", obj], input=source, text=True, capture_output=True, timeout=20
    )
    assert (build.returncode, build.stdout, build.stderr) == (0, "", "")
    executable = tmp_path / "program"
    assert compiler.link_program(obj, executable, tmp_path, LinkOptions())
    execution = subprocess.run([executable], text=True, capture_output=True, timeout=15)
    if diagnostic:
        assert execution.returncode != 0
        assert diagnostic in execution.stderr
    else:
        assert (execution.returncode, execution.stdout, execution.stderr) == (0, stdout, "")
