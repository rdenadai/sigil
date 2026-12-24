"""Helpers for the native tests of `sigilc --test` on tests with parameters."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from tests.e2e.native_harness import compile_program


def property_binary(tmp_path: Path, source: str) -> Path:
    """Compile the tests of a program without running them."""
    ran = run(tmp_path, source, "--filter", "no test has this name")
    assert ran.stdout, ran.stderr
    return tmp_path / "build/program.test"


def run(
    tmp_path: Path, source: str, *options: str, seed: int | None = 42, limits: tuple[float, float] | None = None
) -> subprocess.CompletedProcess[str]:
    program = tmp_path / "program.sl"
    program.write_text(source)
    seeded = () if seed is None else ("--seed", str(seed))
    return compile_program(program, tmp_path / "build", "--test", *seeded, *options, limits=limits)


def results(
    tmp_path: Path, source: str, *options: str, seed: int | None = 42, limits: tuple[float, float] | None = None
) -> dict[str, dict[str, Any]]:
    """The JSON result of each test by name."""
    ran = run(tmp_path, source, "--format=json", *options, seed=seed, limits=limits)
    assert ran.stdout, ran.stderr
    envelope = json.loads(ran.stdout)
    assert envelope["schema"] == "sigilc.tests/1"
    assert not envelope["diagnostics"], envelope["diagnostics"]
    assert ran.returncode == (0 if all(one["status"] == "pass" for one in envelope["results"]) else 1), ran.stderr
    return {one["name"]: one for one in envelope["results"]}


def counterexample(result: dict[str, Any]) -> dict[str, str]:
    assert result["status"] == "fail", result
    assert not result["property"]["flaky"], result
    return result["property"]["counterexample"]
