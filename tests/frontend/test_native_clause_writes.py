"""Check writes in contracts against the semantic analyzer and its diagnostic locations."""

import json
from pathlib import Path

import pytest

from src.cli.command import main
from tests.analyzer.test_contract_writes import REJECTED
from tests.frontend.native_check import run_check

APPLY = """pure fn run(f: Callable[int32, int32] & {{}}, n: int32) -> int32:
    return f(n)
fn f(x: int32) -> int32:
    requires run(lambda y => ({} := y + 1), x) > 0
    return x
"""


@pytest.mark.parametrize(
    ("source", "codes"),
    [
        *[pytest.param(source, ["E0392"], id=name) for name, (source, _) in REJECTED.items()],
        pytest.param(APPLY.format("x"), ["E0366"], id="captured-name"),
        pytest.param(APPLY.format("y"), [], id="lambda-parameter"),
    ],
)
def test_native_contract_writes(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], source: str, codes: list[str]
) -> None:
    entry = tmp_path / "main.sl"
    entry.write_text(source, encoding="utf-8")
    assert main(["check", "--format=json", str(entry)]) == 0
    reference = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [issue["code"] for issue in reference] == codes
    native = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert (native.returncode, native.stderr) == (0, "")
    assert json.loads(native.stdout)["diagnostics"] == reference
