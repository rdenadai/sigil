"""Execute compiler examples that are not marked as strict xfails."""

from pathlib import Path
import json
import os
import shutil
import subprocess
import sys

import pytest

from tests.e2e.native_harness import E2E_SKIP, ROOT
from tests.test_examples import (
    CODEGEN_FAILURES,
    MODULE_SUPPORT_FILES,
    NATIVE_FEATURES,
    NATIVE_SYNTAX,
    RESERVED_FEATURES,
    SEMANTIC_FAILURES,
)


EXAMPLES_DIR = ROOT / "docs/examples"

_EXPECTATIONS = json.loads(Path(__file__).with_name("example_expectations.json").read_text(encoding="utf-8"))
EXPECTED_EXIT_CODES = {entry["path"]: entry["exit_code"] for entry in _EXPECTATIONS}
EXPECTED_OUTPUTS = {entry["path"]: entry["stdout"] for entry in _EXPECTATIONS if entry["stdout"] is not None}


def _passing_examples() -> list[object]:
    cases = []
    included = set()
    excluded = MODULE_SUPPORT_FILES | RESERVED_FEATURES.keys() | CODEGEN_FAILURES.keys()
    excluded |= SEMANTIC_FAILURES.keys() - NATIVE_FEATURES.keys()
    for path in sorted(EXAMPLES_DIR.rglob("*.sl")):
        example = path.relative_to(EXAMPLES_DIR).as_posix()
        if example in excluded:
            continue
        included.add(example)
        python_only = not (os.environ.get("SIGIL_STANDALONE_EXAMPLES") or os.environ.get("SIGIL_STANDALONE_E2E"))
        skip = pytest.mark.skipif(
            (example in NATIVE_SYNTAX or example in NATIVE_FEATURES) and python_only, reason="needs the Sigil compiler"
        )
        cases.append(pytest.param(path, id=example, marks=skip))
    expected = EXPECTED_OUTPUTS.keys() | EXPECTED_EXIT_CODES.keys()
    missing = expected - included
    assert not missing, f"Expected runnable examples missing or excluded: {sorted(missing)}"
    uncovered = included - expected
    assert not uncovered, f"Runnable examples without an output or exit code expectation: {sorted(uncovered)}"
    return cases


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_missing_expected_example_fails_collection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(EXPECTED_OUTPUTS, "missing-example.sl", "")
    with pytest.raises(AssertionError, match="missing-example.sl"):
        _passing_examples()


def test_runnable_example_without_expectation_fails_collection(monkeypatch: pytest.MonkeyPatch) -> None:
    example = "01-basics/02-variables.sl"
    monkeypatch.delitem(EXPECTED_EXIT_CODES, example)
    with pytest.raises(AssertionError, match=example):
        _passing_examples()


def _compile_and_run(path: Path, build_dir: Path, *options: str) -> subprocess.CompletedProcess[str]:
    native = os.environ.get("SIGIL_STANDALONE_EXAMPLES") or os.environ.get("SIGIL_STANDALONE_E2E")
    build_options = ["--build-dir", str(build_dir), *options, str(path)]
    arguments = (
        [str(Path(native).resolve()), "build", *build_options]
        if native
        else [sys.executable, "-m", "src.main", *build_options]
    )
    compile_result = subprocess.run(
        arguments,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=600,  # A slow machine that runs other tests too
    )

    assert compile_result.returncode == 0, f"{path} {options}:\n{compile_result.stdout}\n{compile_result.stderr}"

    executable = build_dir / path.stem
    return subprocess.run(
        [str(executable)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        input="",
        check=False,
        timeout=30,
    )


@pytest.fixture(scope="module")
def build_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One folder for the examples of all workers: the compiler builds the C runtime there once, behind a lock."""
    folder = tmp_path_factory.getbasetemp()
    if "PYTEST_XDIST_WORKER" in os.environ:
        folder = folder.parent
    folder /= "examples"
    folder.mkdir(exist_ok=True)
    return folder


@pytest.mark.parametrize("path", _passing_examples())
def test_passing_example_executes(path: Path, build_dir: Path, tmp_path: Path) -> None:
    if path.stem == "main":  # Several projects have one, and the workers would replace each other's files.
        build_dir = tmp_path
    run_result = _compile_and_run(path, build_dir)
    relative_path = path.relative_to(EXAMPLES_DIR).as_posix()
    expected_exit_code = EXPECTED_EXIT_CODES.get(relative_path, 0)
    assert run_result.returncode == expected_exit_code, (
        f"{path}: expected exit {expected_exit_code}, got {run_result.returncode}"
    )
    if relative_path in EXPECTED_OUTPUTS:
        assert run_result.stdout == EXPECTED_OUTPUTS[relative_path]

    if shutil.which("opt") is not None:
        optimized = _compile_and_run(path, build_dir, "--optimize")
        assert (optimized.returncode, optimized.stdout, optimized.stderr) == (
            run_result.returncode,
            run_result.stdout,
            run_result.stderr,
        )
