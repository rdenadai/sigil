from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_native_numeric_conversion_and_signed_payload(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """literal m: float64 = $value
literal n: int32 = $value

fn main() -> None:
    print(50m - 10m)
    print(50m - (-10m))
    print(-10m)
    print(-(-10m))
    print(-(10m))
    print(-2147483648n)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "40\n60\n-10\n10\n-10\n-2147483648\n"


def test_native_complex_literals_accept_base_prefixed_integer_payloads(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        "fn main() -> None:\n    print(0x10i)\n    print(0b11i)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "0+16i\n0+3i\n"


def test_native_complex_prefixed_overflow_has_compiler_diagnostic(tmp_path: Path) -> None:
    huge_hex = "0x" + "f" * 300 + "i"
    result = run_program(
        tmp_path,
        f"fn main() -> None:\n    print({huge_hex})\n",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert "Complex literal component is out of range for float64" in result.stderr


def test_native_conversion_evaluates_once_and_reuses_payload(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn observe(value: float32) -> float32:
    print('conversion')
    return value

literal m: float32 = observe($value)
literal square: float32 = $value * $value

fn main() -> None:
    let value = 3m
    print(4square)
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "conversion\n16\n3\n"


def test_native_division_conversion_uses_actual_payload(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """literal inverse: float32 = 1.0 / $value

fn main() -> None:
    print(2.0inverse)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "0.5\n"


def test_native_match_conversion_expands_subject_placeholder(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """literal classify: int32 = match $value:
    0 => 7
    _ => 9

fn main() -> None:
    print(3classify)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "9\n"


def test_native_import_uses_private_conversion_symbols_from_source_module(tmp_path: Path) -> None:
    (tmp_path / "units.sl").write_text(
        "record Meter:\n"
        "    value: float64\n\n"
        "fn make_meter(value: int32) -> Meter:\n"
        "    return Meter { value: float64(value) }\n\n"
        "export literal m: Meter = make_meter($value)\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from units import m as u\n"
        "fn make_meter(value: int32) -> int32:\n"
        "    return value * 0 + 99\n\n"
        "fn main() -> None:\n"
        "    let distance = 5u\n"
        "    let negative = -5u\n"
        "    print(distance.value)\n"
        "    print(negative.value)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "5\n-5\n"


def test_native_import_resolves_conversion_globals_in_source_module_scope(tmp_path: Path) -> None:
    (tmp_path / "units.sl").write_text(
        "let offset: int32 = 2\n"
        "export literal m: int32 = $value + offset\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from units import m as u\n"
        "fn main() -> None:\n"
        "    let offset: int32 = 100\n"
        "    print(3u)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "5\n"


def test_native_imported_global_beats_local_option_with_same_name(tmp_path: Path) -> None:
    (tmp_path / "units.sl").write_text(
        "let offset: int32 = 2\n"
        "export literal m: int32 = $value + offset\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from units import m as u\n"
        "fn main() -> None:\n"
        "    let offset: Option[int32] = None\n"
        "    print(3u)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "5\n"


def test_native_default_literal_expansion_uses_source_global_not_prior_argument(tmp_path: Path) -> None:
    (tmp_path / "units.sl").write_text(
        "let offset: int32 = 2\n"
        "export literal m: int32 = $value + offset\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from units import m as u\n"
        "fn value(offset: int32, result: int32 = 3u) -> int32:\n"
        "    return result\n\n"
        "fn main() -> None:\n"
        "    print(value(100))\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "5\n"


def test_native_import_emits_generic_conversion_specialization(tmp_path: Path) -> None:
    (tmp_path / "units.sl").write_text(
        "fn identity[T](value: T) -> T:\n"
        "    return value\n\n"
        "export literal m: int32 = identity[int32]($value)\n",
        encoding="utf-8",
    )

    result = run_program(
        tmp_path,
        "from units import m\n"
        "fn main() -> None:\n"
        "    print(3m)\n",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n"
