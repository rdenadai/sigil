"""Compare native safety findings through the same compiled source fixtures."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.frontend.test_native_lint import run_lint

ROOT = Path(__file__).resolve().parents[2]

FOLDER = """class Folder:
    pub parent: Option[Folder] = None
    pub children: list[Folder] = []
    pub named: map[string, Folder] = {}

fn change(a: Folder, b: Folder, choice: bool) -> None:
"""


def reference(folder: Path) -> list[dict[str, object]]:
    environment = {**os.environ, "PYTHONPATH": str(ROOT)}
    environment.pop("SIGIL_NATIVE_FRONTEND", None)
    environment.pop("SIGIL_NATIVE_CODEGEN", None)
    result = subprocess.run(
        [sys.executable, "-m", "src.cli", "lint", "--format=json", "main.sl"],
        cwd=folder,
        env=environment,
        text=True,
        capture_output=True,
        timeout=20,
    )
    assert (result.returncode, result.stderr) == (0, ""), result.stdout
    return json.loads(result.stdout)["diagnostics"]


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("a.children.append(b)\nb.parent := a", 1),
        ("b.parent := a\na.named.set('b', b)", 1),
        ("a.children.append(b)\nb.children.append(a)", 1),
        ("a.parent := a", 1),
        ("for c in [b]:\n    c.parent := a\n    a.children.append(c)", 1),
        ("a.parent := b\nif choice:\n    b.parent := a", 1),
        ("if choice:\n    a.parent := b\nelse:\n    b.parent := a", 0),
        ("for c in [b]:\n    c.parent := a\na.children.append(b)", 0),
        ("a.parent := b\nb.parent := a\nb.parent := None", 0),
        ("a.children.append(b)\nb.parent := a\na.children.clear()", 0),
        ("a.parent := b\nlet undo = lambda => b.children.append(a)\nundo()", 0),
    ],
)
def test_native_reference_cycles_match_python(native_codegen: Path, tmp_path: Path, body: str, expected: int) -> None:
    source = FOLDER + "".join(f"    {line}\n" for line in body.splitlines())
    (tmp_path / "main.sl").write_text(source)
    result = run_lint(native_codegen, tmp_path, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, ""), result.stdout
    observed = [item for item in json.loads(result.stdout)["diagnostics"] if item["rule"] == "reference-cycle"]
    assert len(observed) == expected
    assert observed == [item for item in reference(tmp_path) if item["rule"] == "reference-cycle"]


def test_native_sqlite_parameter_lint_matches_python(native_codegen: Path, tmp_path: Path) -> None:
    source = """import std.data.sqlite as sqlite

class Lookup:
    pub fn query(self, sql: string) -> string:
        return sql

fn queries(db: sqlite.Database, other: Lookup, value: int64) -> Result[None, Error]:
    let _ = try db.query(`SELECT {value}`)
    let _ = try db.query(values=[value], sql=`SELECT {value}`)
    let _ = try db.query(`SELECT 1`)
    let _ = try db.query('SELECT ?', [value])
    let _ = other.query(`SELECT {value}`)
    return Ok(None)
"""
    (tmp_path / "main.sl").write_text(source)
    result = run_lint(native_codegen, tmp_path, "--format=json", "main.sl")
    findings = json.loads(result.stdout)["diagnostics"]
    if len(findings) == 1 and (
        findings[0]["stage"],
        findings[0]["file"],
        findings[0]["message"],
    ) == (
        "analyzer",
        "<std>/data/sqlite.sl",
        "Native analyzer has no implementation for this feature",
    ):
        pytest.xfail("the native analyzer cannot yet load std.data.sqlite")
    assert (result.returncode, result.stderr) == (0, ""), result.stdout
    observed = [item for item in findings if item["rule"] == "sql-template"]
    assert [item["line"] for item in observed] == [8, 9]
    assert observed == [item for item in reference(tmp_path) if item["rule"] == "sql-template"]
