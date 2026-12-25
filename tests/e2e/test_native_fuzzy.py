"""The package `fuzzy`: its own tests, and what ends the program."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, ROOT, asan_binary, compile_program, require_asan, run_asan_binary

# Coverage: docs/examples/02-intermediate/36-fuzzy/main.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP]

PACKAGE = ROOT / "packages/fuzzy"
EXAMPLE = ROOT / "docs/examples/02-intermediate/36-fuzzy/main.sl"


def test_the_tests_of_the_package_pass(tmp_path: Path) -> None:
    result = compile_program(PACKAGE, tmp_path / "build", "--test")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "0 failed" in result.stdout


def test_the_example_leaves_no_memory(tmp_path: Path) -> None:
    require_asan()
    result = compile_program(EXAMPLE, tmp_path / "build")
    assert result.returncode == 0, result.stderr
    found = run_asan_binary(asan_binary(tmp_path, tmp_path / "build/main.ll"))
    assert found.stdout == "0.5\n[0, 0.25, 1]\n83.3\n66.4\n16.7\nNone\n"


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("fuzzy.rises(low, low)", "requires start < end"),
        ("fuzzy.falls(low, low)", "requires start < end"),
        ("fuzzy.triangle(0, low, 1)", "requires left <= top <= right"),
        ("fuzzy.trapezoid(0, 3, low, 9)", "requires left <= top_start <= top_end <= right"),
        ("fuzzy.trapezoid(low, low, low, low)", "requires left < right"),
        ("fuzzy.bell(1, low - low)", "requires width > 0"),
        ("fuzzy.rises(low, low / (low - low))", "requires is_finite(start) and is_finite(end)"),
        ("fuzzy.bell(0, 1).at(0 / (low - low))", "requires value == value: NaN has no degree"),
        ("fuzzy.both(low, 0)", "requires is_degree(a) and is_degree(b)"),
        ("fuzzy.opposite(-low)", "requires is_degree(a)"),
        ("fuzzy.center([0, 1], [low])", "requires places.len() == degrees.len()"),
        ("fuzzy.Controller[bool](low, low)", "requires low < high"),
        ("fuzzy.Controller[bool](0, low, steps=int64(low) - 2)", "requires steps > 0"),
    ],
)
def test_a_mistake_in_a_call_blames_the_call(tmp_path: Path, line: str, message: str) -> None:
    result = run(tmp_path, line)
    assert (result.returncode, result.stdout) == (250, "")
    assert result.stderr.startswith(f"contract violated: {message}\n"), result.stderr
    assert "caller: " in result.stderr and "main.sl:6:" in result.stderr, result.stderr


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("fuzzy.center([0, 1], [0, low])", "assertion failed"),
        ("fuzzy.center([1, 0], [0, 1])", "assertion failed"),
        ("one.decide(true)", "assertion failed"),
    ],
)
def test_wrong_degrees_and_places_end_the_program(tmp_path: Path, line: str, message: str) -> None:
    result = run(tmp_path, f"let one = made(low)\n    {line}")
    assert (result.returncode, result.stdout) == (250, "")
    assert message in result.stderr


def run(folder: Path, line: str):
    (folder / "sigil.toml").write_text(
        f'[package]\nname = "app"\nversion = "0.1.0"\n\n[dependencies]\nfuzzy = {{ path = "{PACKAGE}" }}\n'
    )
    program = folder / "main.sl"
    program.write_text(
        "import fuzzy.logic as fuzzy\n\nfn main() -> None:\n"
        f"    let low: float64 = 2 * 1.0\n    let _ = low\n    {line}\n"
        "\nfn made(degree: float64) -> fuzzy.Controller[bool]:\n    let one = fuzzy.Controller[bool](0, 1)\n"
        "    one.rule(lambda now => degree, fuzzy.rises(0, 1))\n    return one\n"
    )
    return compile_program(program, folder / "build", "--run")
