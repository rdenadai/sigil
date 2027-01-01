"""Check complex arithmetic, scalar conversions and aggregate layout."""

from pathlib import Path
import signal

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_complex_values_work_in_functions_and_records(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """record Sample:
    value: complex

fn read() -> Sample:
    return Sample { value: 2 + 3i }

fn main():
    let sample = read()
    let other = complex(1.0, 4.0)
    let value = sample.value
    print(value * other)
    print(value / other)
    print(-2i)
    print(value != 2)
    print(complex(2.0, 0.0) == 2)
    print(value is value)
    value += 1
    print(value)
    print(sample)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "-10+11i\n0.8235294117647058-0.29411764705882354i\n0-2i\ntrue\ntrue\ntrue\n3+3i\nSample { value: 2+3i }\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_complex_division_by_zero_traps(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main():
    print(complex(1.0, 1.0) / complex(0.0, 0.0))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout) == (-signal.SIGILL, "")
    assert "complex division by zero" in result.stderr


@pytest.mark.e2e
def test_prefixed_imaginary_literals_round_to_nearest_even(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main():
    assert 0b101i == 5i
    assert 0o170i == 120i
    assert 0x20_0000_0000_0001i == 9007199254740992i
    assert 0x20_0000_0000_0003i == 9007199254740996i
    assert 0x1_0000_0000_0000_0000i == 18446744073709551616i
    print('ok')
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "ok\n", "")
