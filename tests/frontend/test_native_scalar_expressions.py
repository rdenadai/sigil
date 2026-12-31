"""Exercise scalar type members and chained comparisons in the Sigil frontend."""

from pathlib import Path

import pytest

from src.cli import main
from tests.frontend.test_native_objects import build_and_run


PRIMITIVE_SOURCE = r"""fn main():
    print(float64.parse(text='12.5'))
    print(byte.parse('256'))
    print(bool.parse('true'))
    print(char.parse('🙂'))
    print(int32.parse('1\02'))
    print(string.parse('hello'))
    print(int64.lowest())
    print(int8.highest())
    print(float32.lowest())
    print(bool.default())
    print(string.default().len())
"""
PRIMITIVE_OUTPUT = (
    "Ok(12.5)\nErr(cannot parse '256' as byte)\nOk(true)\nOk(U+1F642)\n"
    "Err(cannot parse string containing NUL as int32)\nOk(hello)\n-9223372036854775808\n127\n-inf\nfalse\n0\n"
)


@pytest.mark.e2e
def test_native_codegen_calls_scalar_static_members(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(PRIMITIVE_SOURCE)
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, PRIMITIVE_OUTPUT, "")


@pytest.mark.e2e
def test_native_frontend_passes_scalar_static_members_to_llvm(
    native_frontend: None, tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(PRIMITIVE_SOURCE)
    assert main(["run", str(source)]) == 0
    captured = capfd.readouterr()
    assert (captured.out, captured.err) == (PRIMITIVE_OUTPUT, "")


@pytest.mark.e2e
def test_native_codegen_short_circuits_chains_and_keeps_owned_operands(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn midpoint() -> int32:
    print('middle')
    return 5
fn marked(text: string) -> string:
    print(text)
    return text.upper()
fn failed() -> Result[string, string]:
    return Err('stop')
fn compare_checked() -> Result[bool, string]:
    return Ok(marked('a') < (try failed()) < marked('skipped'))
fn main():
    print(0 < midpoint() < 10)
    print(10 < 5 < midpoint())
    print(marked('a') < marked('b') <= marked('b'))
    print(marked('z') < marked('a') < marked('skipped'))
    print(compare_checked())
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "middle\ntrue\nfalse\na\nb\nb\ntrue\nz\na\nfalse\na\nErr(stop)\n",
        "",
    )


@pytest.mark.e2e
def test_native_codegen_numeric_choices_take_the_other_operand_type(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn condition(value: bool) -> bool:
    print('condition')
    return value

fn main() -> None:
    let wide: float64 = 3.0
    let count: int64 = 7
    let tiny: int8 = 0
    print((condition(true) ? 1.0 : 1e80) / wide)
    print(count + ((condition(false) ? 1 : -2)))
    let selected = count + match 2:
        1 if condition(false) => 8
        _ => condition(true) ? 2 : -1
    print(selected)
    tiny += (condition(true) ? -128 : 127)
    print(tiny)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "condition\n0.3333333333333333\ncondition\n5\ncondition\n9\ncondition\n-128\n",
        "",
    )


@pytest.mark.e2e
def test_float_literal_operations_keep_full_float64_range(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main():
    let wide: float64 = 1e300
    print((1e300) / wide)
    print((-1e300) / wide)
    print(wide * (1e-300))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "1\n-1\n1\n", "")


@pytest.mark.e2e
def test_literal_division_uses_the_declared_float_width(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main():
    let wide: float64 = (1 + 1) / 3
    let numerator: int32 = 1
    print(float64(1 / 3))
    print(wide)
    print(float64(numerator / 3))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "0.3333333333333333\n0.6666666666666666\n0.3333333432674408\n",
        "",
    )


@pytest.mark.e2e
def test_numeric_chains_contextualize_literals_and_evaluate_once(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn midpoint() -> int64:
    print('middle')
    return 8
fn main():
    let scale: float64 = 1e80
    print(1.5 < scale < 1e300)
    print(0 <= midpoint() < 16)
    print(2_147_483_648 > 1 > 0)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "true\nmiddle\ntrue\ntrue\n", "")


@pytest.mark.e2e
def test_native_bitwise_complement_preserves_integer_width(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main():
    let small: int8 = 127
    let wide = int64(1) << 47
    print(~small)
    print(~0)
    print(~wide)
    print(wide & ~wide)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "-128\n-1\n-140737488355329\n0\n", "")


@pytest.mark.parametrize(
    "source,code",
    [
        ("let value = $value\n", "E0371"),
        ("literal t: float32 = $value * $value\nlet value = 1e300t\n", "E0380"),
        ("literal t: float32 = $value * 1e300\nlet value = 1.0t\n", "E0380"),
        ("fn one(x: int32) -> int32:\n    return x\nliteral m: int32 = one($value, 2)\n", "E0306"),
        (
            "fn first[T](a: T, b: T) -> T:\n"
            "    return a\n"
            "fn show(wide: int64, small: int8) -> None:\n"
            "    let value = first(match wide:\n"
            "        1 => 3\n"
            "        _ => small\n"
            "    , wide)\n",
            "E0373",
        ),
    ],
)
def test_numeric_literal_diagnostics_retain_source_positions_and_operand_order(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], source: str, code: str
) -> None:
    import json

    from src.cli.command import main as check
    from tests.frontend.native_check import run_check

    entry = tmp_path / "main.sl"
    entry.write_text(source)
    assert check(["check", "--format=json", str(entry)]) == 0
    expected = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [issue["code"] for issue in expected] == [code]
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, "")
    assert json.loads(result.stdout)["diagnostics"] == expected
