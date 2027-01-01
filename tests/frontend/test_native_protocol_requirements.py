"""Protocol requirements. Coverage program: docs/examples/03-advanced/16-protocols.sl."""

import json
from pathlib import Path

import pytest

from src.cli.command import main
from tests.frontend.native_check import run_check


@pytest.mark.parametrize(
    ("source", "stage", "code"),
    [
        pytest.param(
            "protocol P:\n    fn identity[T](self, item: T) -> T\n", "parser", None, id="method-type-parameters"
        ),
        pytest.param(
            "protocol P:\n    static fn make[T](item: T) -> Self\n", "parser", None, id="static-type-parameters"
        ),
        pytest.param(
            "fn read[T: Default](value: T):\n    let _ = value.default\n",
            "analyzer",
            "semantic",
            id="static-read-through-instance",
        ),
        pytest.param(
            "fn read[T: Default](value: T):\n    let _ = value.default()\n",
            "analyzer",
            "E0368",
            id="static-call-through-instance",
        ),
        pytest.param(
            "protocol Reader[T]:\n    fn read(self) -> T\n"
            "fn read(item: Reader[int32]) -> int32:\n    return item.read()\n",
            "",
            None,
            id="protocol-type-parameters",
        ),
        pytest.param(
            "class Box:\n    pub fn identity[T](self, item: T) -> T:\n        return item\n",
            "",
            None,
            id="class-method-type-parameters",
        ),
    ],
)
def test_protocol_requirement_diagnostics(
    native_check_binary: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    source: str,
    stage: str,
    code: str | None,
) -> None:
    entry = tmp_path / "main.sl"
    entry.write_text(source)
    args = ["--format=json", str(entry)]
    assert main(["check", *args]) == 0
    expected = json.loads(capsys.readouterr().out)["diagnostics"]
    assert [(item["stage"], item["code"]) for item in expected] == ([(stage, code)] if stage else [])
    result = run_check(native_check_binary, tmp_path, *args)
    assert (result.returncode, result.stderr) == (0, "")
    assert json.loads(result.stdout)["diagnostics"] == expected
