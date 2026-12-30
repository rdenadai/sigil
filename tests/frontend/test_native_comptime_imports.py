"""Exercise imported calls in the standalone compile-time evaluator."""

from pathlib import Path
import json
import os
import subprocess

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_comptime_keeps_the_lexical_module_of_a_callee(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "factor.sl").write_text(
        """export const FACTOR: int32 = 3

export pure fn next(value: int32) -> int32:
    return value + 1
""",
        encoding="utf-8",
    )
    (tmp_path / "formula.sl").write_text(
        """import factor as base
from factor import FACTOR as STEP
from factor import next as bump

const OFFSET: int32 = 10

pure fn adjust(value: int32) -> int32:
    return bump(value) + OFFSET

export pure fn score(value: int32) -> int32:
    return adjust(value) * STEP + base.FACTOR
""",
        encoding="utf-8",
    )
    (tmp_path / "main.sl").write_text(
        """import formula as calc
from formula import score as imported_score

const OFFSET: int32 = 100

pure fn adjust(value: int32) -> int32:
    return value + OFFSET

const QUALIFIED = comptime calc.score(adjust(1))
const DIRECT = comptime imported_score(2)

fn main() -> None:
    print(QUALIFIED)
    print(DIRECT)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "339\n42\n", "")


@pytest.mark.parametrize(
    ("worker", "source", "code"),
    [
        (
            """fn emit() -> int32:
    print('effect')
    return 1

export fn run() -> int32:
    return emit()
""",
            "from worker import run\n\nconst RESULT = comptime run()\n",
            "E0406",
        ),
        (
            """fn forever() -> int32:
    return forever()

export fn run() -> int32:
    return forever()
""",
            "import worker as work\n\nconst RESULT = comptime work.run()\n",
            "E0409",
        ),
    ],
)
def test_native_comptime_checks_effects_and_recursion_across_imports(
    native_codegen: Path, tmp_path: Path, worker: str, source: str, code: str
) -> None:
    (tmp_path / "worker.sl").write_text(worker, encoding="utf-8")
    main = tmp_path / "main.sl"
    main.write_text(source, encoding="utf-8")
    checked = subprocess.run(
        [native_codegen, "check", "--format=json", main],
        cwd=tmp_path,
        env={**os.environ, "PATH": ""},
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    if code in {"E0408", "E0409"}:
        assert diagnostics == []  # No build has primed the evaluator.
    else:
        assert [(entry["code"], entry["stage"]) for entry in diagnostics] == [(code, "analyzer")]
    built = subprocess.run(
        [native_codegen, "build", main],
        cwd=tmp_path,
        env={**os.environ, "PATH": ""},
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert built.returncode == 1
    assert f"error[{code}]" in built.stderr


def test_native_purity_checks_effects_in_imported_generic_calls(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "helper.sl").write_text(
        """export fn echo[T](value: T) -> T:
    print('effect')
    return value
""",
        encoding="utf-8",
    )
    main = tmp_path / "main.sl"
    main.write_text(
        """import helper as helpers

pure fn answer(value: int32) -> int32:
    return helpers.echo[int32](value)
""",
        encoding="utf-8",
    )
    checked = subprocess.run(
        [native_codegen, "check", "--format=json", main],
        cwd=tmp_path,
        env={**os.environ, "PATH": ""},
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    diagnostics = json.loads(checked.stdout)["diagnostics"]
    assert [(entry["code"], entry["stage"]) for entry in diagnostics] == [("E0390", "analyzer")]
    assert "calls 'echo', which prints" in diagnostics[0]["message"]
