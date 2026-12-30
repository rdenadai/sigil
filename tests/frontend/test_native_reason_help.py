"""Migration help for standard errors in docs/examples/02-intermediate/22-files.sl."""

import json
from pathlib import Path

import pytest

from src.cli.command import main
from tests.frontend.native_check import run_check


@pytest.mark.parametrize(
    ("module", "name", "use"),
    [
        ("files.io", "IoError", "print(error.code == 'not_found')"),
        ("network.net", "NetError", "print('dns_failed' != error.code)"),
        ("numbers.matrix", "MatrixError", "print(error.code == 'ragged')"),
        ("concurrent.worker", "WorkerError", "print(error.code == 'worker_failure')"),
        ("system.shared", "SharedError", "print(error.code == 'no_such')"),
        ("numbers.random", "RandomError", "print(error.code == 'unavailable')"),
        ("system.process", "ProcessError", "print(error.code)"),
        ("files.io", "IoError", "print(IoError { code: 'x', message: 'm' })"),
        ("files.io", "IoError", "match error:\n        IoError { code } => print(code)"),
        ("", "IoError", "print(error.code == 'not_found')"),
    ],
)
def test_help_uses_the_actual_reason_enum(
    native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], module: str, name: str, use: str
) -> None:
    entry = tmp_path / "main.sl"
    declaration = f"from std.{module} import {name}" if module else "record IoError:\n    message: string"
    entry.write_text(f"{declaration}\nfn show(error: {name}):\n    {use}\nfn main():\n    print(1)\n")
    args = ["--format=json", str(entry)]
    assert main(["check", *args]) == 0
    expected = json.loads(capsys.readouterr().out)["diagnostics"]
    assert expected[0]["code"] == "E0308"
    assert ("reason" in expected[0]["help"]) == bool(module)
    result = run_check(native_check_binary, tmp_path, *args)
    assert (result.returncode, result.stderr) == (0, "")
    assert json.loads(result.stdout)["diagnostics"] == expected
