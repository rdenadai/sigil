"""Match the reference checker's selection and coverage of match patterns."""

import json
from pathlib import Path

import pytest

from src.cli.command import main
from tests.frontend.native_check import run_check
from tests.frontend.test_native_objects import build_and_run


def check_patterns(
    compiler: Path, folder: Path, capsys: pytest.CaptureFixture[str], source: str, codes: list[str]
) -> None:
    entry = folder / "main.sl"
    entry.write_text(source)
    assert main(["check", "--format=json", str(entry)]) == 0
    expected = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [error["code"] for error in expected] == codes
    result = run_check(compiler, folder, "--format=json", entry.name)
    assert json.loads(result.stdout)["diagnostics"] == expected


@pytest.mark.parametrize(
    ("kind", "arms", "codes"),
    [
        ("int32", "None => 0\n        v: int32 => 1", ["E0321"]),
        ("Union[int32, string]", "None => 0\n        v: int32 => 1\n        s: string => 2", ["E0321"]),
        ("Union[int32, string]", "None => 0\n        v: int32 => 1", []),
        ("int32", "None => 0\n        v: int32 if v > 0 => 1", []),
        ("int32", "v: int32 => 1", []),
    ],
)
def test_optional_catch_all_binding(
    native_check_binary: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    kind: str,
    arms: str,
    codes: list[str],
) -> None:
    source = f"fn f(x: Option[{kind}]) -> int32:\n    return match x:\n        {arms}\n        other => 3\n"
    check_patterns(native_check_binary, tmp_path, capsys, source, codes)


def test_single_variant_does_not_cover_the_whole_optional_enum(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = """enum Color:
    Red
    Green

fn f(x: Option[Color]) -> int32:
    return match x:
        None => 0
        Red: Color => 1
        other => 2
"""
    check_patterns(native_check_binary, tmp_path, capsys, source, [])


@pytest.mark.parametrize(
    ("members", "pattern", "codes"),
    [
        ("int8, string", "0..200", ["E0322"]),
        ("int8, float32", "0..200", ["E0322"]),
        ("int8, string", "-129..0", ["E0322"]),
        ("int8, string", "-128..=127", []),
        ("int8, float32", "0..127", []),
        ("int32, string", "0..2147483648", ["E0322"]),
        ("int64, string", "0..2147483648", []),
        ("int8, string", "30..10", ["E0376"]),
    ],
)
def test_range_requires_one_integer_member_for_both_endpoints(
    native_check_binary: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    members: str,
    pattern: str,
    codes: list[str],
) -> None:
    source = f"fn f(x: Union[{members}]):\n    match x:\n        {pattern} => print(1)\n        _ => print(2)\n"
    check_patterns(native_check_binary, tmp_path, capsys, source, codes)


@pytest.mark.parametrize("length", [12, 68, 250, 1000])
def test_long_variant_spelling(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], length: int
) -> None:
    name = "A" * length
    typo = name[:-1] + "B"
    source = (
        f"enum Kind:\n    {name}\nfn f(x: Kind):\n    match x:\n        {typo} => print(0)\n        _ => print(1)\n"
    )
    check_patterns(native_check_binary, tmp_path, capsys, source, ["E0321"])


@pytest.mark.parametrize(
    ("arms", "codes"),
    [
        ("Red => 1\n        Green => 2", []),
        ("Red => 1\n        other => 2", []),
        ("Red if false => 1\n        Green => 2\n        _ => 3", []),
        ("Red => 1\n        Green => 2\n        other => 3", ["E0321"]),
        ("Red: Color => 1\n        Green: Color => 2\n        _ => 3", ["E0321"]),
        ("Red => 1\n        Red => 2\n        Green => 3", ["E0321"]),
        ("v: Color => 1\n        Red => 2", ["E0321"]),
    ],
)
def test_optional_enum_coverage(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], arms: str, codes: list[str]
) -> None:
    source = f"""enum Color:
    Red
    Green
fn f(x: Option[Color]) -> int32:
    return match x:
        None => 0
        {arms}
"""
    check_patterns(native_check_binary, tmp_path, capsys, source, codes)


@pytest.mark.e2e
def test_optional_enum_bare_variants_execute(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """enum Shape:
    Circle { radius: float64 }
    Rect { width: float64, height: float64 = 1.0 }
    Empty

fn identify(s: Option[Shape]) -> int32:
    return match s:
        None => 0
        Circle => 1
        Rect => 2
        Empty => 3

fn main() -> None:
    print(identify(None))
    print(identify(Shape.Circle { radius: 2.0 }))
    print(identify(Shape.Rect { width: 3.0 }))
    print(identify(Shape.Empty))
"""
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "0\n1\n2\n3\n", "")


@pytest.mark.parametrize(
    ("index", "arms", "codes"),
    [
        ("T", ["Num: Val[T]", "Truth { yes }: Val[T]", "Less: Val[T]"], []),
        ("T", ["Num: Val[T]", "Truth { yes }: Val[T]", "Less: Val[T]", "_"], []),
        ("T", ["Num: Val[T]", "Truth", "Less", "other"], []),
        ("T", ["Num: Val[T]", "Num: Val[T]", "_"], ["E0321"]),
        ("T", ["Num: Val[T] if false", "Num: Val[T]", "_"], []),
        ("T", ["Num", "Truth", "Less: Val[T]", "_"], ["E0321"]),
        ("int32", ["Num: Val[int32]", "Less: Val[int32]", "_"], ["E0321"]),
    ],
)
def test_optional_gadt_arm_coverage(
    native_check_binary: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    index: str,
    arms: list[str],
    codes: list[str],
) -> None:
    # docs/examples/03-advanced/15h-gadts.sl
    source = f"""enum Val[T]:
    Num {{ value: int32 }} -> Val[int32]
    Truth {{ yes: bool }} -> Val[bool]
    Less {{ inner: Val[T] }}

fn inspect[T](value: Option[Val[{index}]]) -> int32:
    return match value:
        None => 0
"""
    source += "".join(f"        {arm} => {number}\n" for number, arm in enumerate(arms, 1))
    check_patterns(native_check_binary, tmp_path, capsys, source, codes)
