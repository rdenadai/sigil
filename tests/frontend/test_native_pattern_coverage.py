"""Check the witnesses emitted by the standalone analyzer for partial matches."""

import json
from pathlib import Path

import pytest

from tests.frontend.native_check import run_check


DECLARATIONS = """enum Light:
    Red
    Green
record Pair:
    left: Light
    right: bool
enum Val[T]:
    Num { value: int32 } -> Val[int32]
    Truth { yes: bool } -> Val[bool]
    Less { inner: Val[T] }
"""


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("subject", "arms", "witness"),
    [
        ("tuple[Light, bool]", ["(Red, _)", "(_, true)"], "(Green, false)"),
        ("Pair", ["Pair { left: Red }", "Pair { right: true }"], "Pair { left: Green, right: false }"),
        ("Result[bool, Light]", ["Ok(true)", "Ok(false) if 1 > 2", "Err(_)"], "Ok(false)"),
        ("Option[bool]", ["None", "true"], "false"),
        ("tuple[Val[T], Val[T]]", ["(Num, Num)", "(Less, _)", "(_, Less)"], "(Truth, Truth)"),
    ],
)
def test_native_coverage_suggests_a_missing_arm(
    native_codegen: Path, tmp_path: Path, subject: str, arms: list[str], witness: str
) -> None:
    def check(patterns: list[str]) -> list[dict]:
        generic = "[T]" if "Val[T]" in subject else ""
        source = DECLARATIONS + f"fn inspect{generic}(value: {subject}) -> int32:\n    return match value:\n"
        source += "".join(f"        {pattern} => {index}\n" for index, pattern in enumerate(patterns))
        (tmp_path / "main.sl").write_text(source)
        result = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
        return json.loads(result.stdout)["diagnostics"]

    (error,) = check(arms)
    assert error["code"] == "E0320"
    assert error["note"].endswith(witness)
    assert error["help"] == f"Add an arm such as `{witness} => ...`, or a final `_` arm"
    assert check([*arms, witness]) == []
