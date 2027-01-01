"""Run native lint and compare the CLI diagnostic contract with the reference."""

import json
import os
from pathlib import Path
import subprocess

import pytest

PROGRAM = """fn f(value: int32) -> int32:
    return match value:
        0 => 0
        0 => 1
        _ => 2

fn main() -> None:
    print(f(1))
    return
    print('unreachable')
"""


def run_lint(compiler: Path, folder: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [compiler, "lint", *args],
        cwd=folder,
        env={**os.environ, "PATH": ""},
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )


def test_native_lint_reports_structural_findings(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(PROGRAM)
    result = run_lint(native_codegen, tmp_path, "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, "")
    diagnostic = json.loads(result.stdout)
    assert diagnostic["schema"] == "sigilc.diagnostics/1"
    assert diagnostic["file"] == "main.sl"
    assert [(item["code"], item["rule"], item["line"], item["severity"]) for item in diagnostic["diagnostics"]] == [
        ("L0005", "duplicate-match-arm", 4, "warning"),
        ("L0003", "unreachable-code", 10, "warning"),
    ]


@pytest.mark.parametrize("inline", [False, True])
def test_native_lint_respects_manifest_levels_and_suppression(
    native_codegen: Path, tmp_path: Path, inline: bool
) -> None:
    manifest = '[package]\nname = "example"\nversion = "0.1.0"\n[lint]\ndeny = ["duplicate-match-arm"]\n'
    (tmp_path / "sigil.toml").write_text(manifest)
    program = PROGRAM.replace(
        "    print('unreachable')",
        "    print('unreachable')  # sigil-lint: allow(unreachable-code)"
        if inline
        else "    # sigil-lint: allow(unreachable-code)\n    print('unreachable')",
    )
    (tmp_path / "main.sl").write_text(program)
    result = run_lint(native_codegen, tmp_path, "--format=json")
    assert (result.returncode, result.stderr) == (1, "")
    entries = json.loads(result.stdout)["diagnostics"]
    assert [(item["rule"], item["severity"]) for item in entries] == [("duplicate-match-arm", "error")]


def test_native_lint_discovers_sources_and_keeps_reporting_after_compile_error(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "a.sl").write_text("fn main(:\n")
    (tmp_path / "b.sl").write_text(PROGRAM)
    (tmp_path / ".hidden").mkdir()
    (tmp_path / ".hidden" / "c.sl").write_text("fn main(:\n")
    result = run_lint(native_codegen, tmp_path, "--format=json")
    assert result.returncode == 1
    entries = json.loads(result.stdout)["diagnostics"]
    assert entries[0]["stage"] == "parser"
    assert all(item["file"] == "b.sl" for item in entries[1:])
    assert len(entries) == 3


def test_native_lint_identifies_failed_targets_and_continues(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "broken.sl").write_text("fn main():\n    print(missing)\n")
    (tmp_path / "good.sl").write_text("let unused = 1\n")
    (tmp_path / "link").symlink_to(tmp_path / "good.sl")
    targets = ["link", "absent.sl", "broken.sl", "good.sl"]
    result = run_lint(native_codegen, tmp_path, *targets)
    assert result.returncode == 1
    assert result.stderr == "Error: refusing to follow symlink 'link'.\nError: File 'absent.sl' not found.\n"
    assert result.stdout.startswith("broken.sl: not linted; it does not compile\n")
    assert "unused variable `unused`" in result.stdout
    report = run_lint(native_codegen, tmp_path, "--format=json", *targets)
    assert (report.returncode, report.stderr) == (1, result.stderr)
    envelope = json.loads(report.stdout)
    assert envelope["file"] is None
    assert [(item["file"], item["stage"]) for item in envelope["diagnostics"]] == [
        ("broken.sl", "analyzer"),
        ("good.sl", "lint"),
    ]


@pytest.mark.parametrize("manifest", [True, False])
def test_native_lint_distinguishes_entry_and_dependency_paths(
    native_codegen: Path, tmp_path: Path, manifest: bool
) -> None:
    if manifest:
        (tmp_path / "sigil.toml").write_text('[package]\nname = "demo"\n')
    entry = tmp_path / "main.sl"
    entry.write_text("fn main():\n    print(missing)\n")
    failed = run_lint(native_codegen, tmp_path, "--format=json", "main.sl")
    [error] = json.loads(failed.stdout)["diagnostics"]
    assert (failed.returncode, error["file"], error["code"]) == (1, "main.sl", "E0361")
    entry.write_text("import util\nfn main():\n    util.bad()\n")
    (tmp_path / "util.sl").write_text("export fn bad():\n    print(missing)\n")
    failed = run_lint(native_codegen, tmp_path, "--format=json", str(entry))
    report = json.loads(failed.stdout)
    assert report["file"] == str(entry)
    [error] = report["diagnostics"]
    assert (failed.returncode, error["file"], error["code"]) == (1, "util.sl", "E0361")


@pytest.mark.parametrize(
    ("config", "positions"),
    [
        ('lint = { deny = ["unused-thing"] }\n', [(1, 18, 32)]),
        ('lint.deny = [\n    "unused-variable",\n    "unused-thing",\n]\n', [(3, 5, 19)]),
        ('[lint]\nwarn = ["unused-thing"]\nallow = ["unused-thing"]\n', [(2, 9, 23), (3, 10, 24)]),
        ('[lint.deny]\nrules = ["unused-variable"]\n', [(1, 7, 11)]),
    ],
)
def test_native_lint_config_uses_the_declaring_key(
    native_codegen: Path, tmp_path: Path, config: str, positions: list[tuple[int, int, int]]
) -> None:
    manifest = tmp_path / "sigil.toml"
    manifest.write_text(config + '[package]\nname = "demo"\n')
    (tmp_path / "main.sl").write_text("fn main():\n    print(1)\n")
    report = run_lint(native_codegen, tmp_path, "--format=json", "main.sl")
    assert (report.returncode, report.stderr) == (1, "")
    errors = json.loads(report.stdout)["diagnostics"]
    assert all(error["file"] == str(manifest) and error["code"] == "lint-config" for error in errors)
    assert [(item["line"], item["column"], item["endColumn"]) for item in errors] == positions


def test_destructuring_assignment_uses_existing_names(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn pair() -> tuple[int32, int32]:
    return (1, 2)
fn main():
    let b = 1
    let unused = 2
    (b, _) := pair()
"""
    )
    result = run_lint(native_codegen, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0 and not result.stderr
    [finding] = json.loads(result.stdout)["diagnostics"]
    assert (finding["code"], finding["message"]) == ("L0001", "unused variable `unused`")
