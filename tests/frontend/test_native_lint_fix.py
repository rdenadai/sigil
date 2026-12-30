"""Native import fixes preserve source bytes, mode and program validity."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.frontend.test_native_lint import run_lint
from tests.frontend.test_native_lint_names import ROOT, UTIL


@pytest.mark.parametrize(
    ("original", "changed", "extra"),
    [
        ("from util import triple as ignored, double, Point", "from util import double", ""),
        (
            "from util import triple, double\r\npure fn square(n: int64) -> int64:\r\n"
            "    return n * n\r\nconst VALUE = square(2) ** 2",
            "from util import double\r\npure fn square(n: int64) -> int64:\r\n"
            "    return n * n\r\nconst VALUE = (comptime square(2)) ** 2",
            "    print(VALUE)\n",
        ),
        (
            "from util import double, triple,  Point",
            "from util import double, Point",
            "    print(Point { x: 1, y: 2 }.x)\n",
        ),
        (
            "from util import triple, double,  Point",
            "from util import double,  Point",
            "    print(Point { x: 1, y: 2 }.x)\n",
        ),
    ],
)
def test_native_lint_fix_keeps_other_bytes(
    native_codegen: Path, tmp_path: Path, original: str, changed: str, extra: str
) -> None:
    (tmp_path / "util.sl").write_text(UTIL)
    source = tmp_path / "main.sl"
    raw = (original + "  # utilities\r\n\nfn main() -> None:\r\n    let unused = double(1)\n" + extra).encode()
    source.write_bytes(raw)
    source.chmod(0o640)
    result = run_lint(native_codegen, tmp_path, "--fix", "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, ""), result.stdout
    assert source.read_bytes() == raw.replace(original.encode(), changed.encode(), 1)
    assert source.stat().st_mode & 0o777 == 0o640
    assert sorted(path.name for path in tmp_path.iterdir()) == ["main.sl", "util.sl"]
    observed = json.loads(result.stdout)["diagnostics"]
    assert [item["message"] for item in observed] == ["unused variable `unused`"]

    source.write_bytes(raw)
    environment = {**os.environ, "PYTHONPATH": str(ROOT)}
    environment.pop("SIGIL_NATIVE_FRONTEND", None)
    environment.pop("SIGIL_NATIVE_CODEGEN", None)
    expected = subprocess.run(
        [sys.executable, "-m", "src.cli", "lint", "--fix", "--format=json", "main.sl"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert (expected.returncode, expected.stderr) == (0, ""), expected.stdout
    assert source.read_bytes() == raw.replace(original.encode(), changed.encode(), 1)
    assert observed == json.loads(expected.stdout)["diagnostics"]


@pytest.mark.parametrize(
    ("code", "status"),
    [
        ("from util import double, triple\nfn main() -> None:\n    print(1)\n", 0),
        ("from util import double, triple\nfn main() -> None:\n    print(double(missing))\n", 1),
        ("from util import double, triple\nfn main(:\n", 1),
        (
            "from util import double, triple # sigil-lint: allow(unused-import)\n"
            "fn main() -> None:\n    print(double(1))\n",
            0,
        ),
    ],
)
def test_native_lint_fix_preserves_unfixable_or_suppressed_imports(
    native_codegen: Path, tmp_path: Path, code: str, status: int
) -> None:
    (tmp_path / "util.sl").write_text(UTIL)
    source = tmp_path / "main.sl"
    source.write_text(code)
    result = run_lint(native_codegen, tmp_path, "--fix", "main.sl")
    assert result.returncode == status
    assert source.read_text() == code


def test_native_lint_fix_checks_module_imports_with_the_project_manifest(native_codegen: Path, tmp_path: Path) -> None:
    library = tmp_path / "library"
    library.mkdir()
    (library / "sigil.toml").write_text('[package]\nname = "library"\nversion = "1.0.0"\n')
    (library / "ops.sl").write_text(
        "module library.ops\nexport fn double(value: int32) -> int32:\n    return value * 2\n"
        "export fn triple(value: int32) -> int32:\n    return value * 3\n"
    )
    project = tmp_path / "project"
    project.mkdir()
    (project / "sigil.toml").write_text(
        '[package]\nname = "project"\nversion = "1.0.0"\n\n[dependencies]\nlibrary = { path = "../library" }\n'
    )
    source = project / "main.sl"
    original = "from library.ops import double, triple\nfn main() -> None:\n    print(double(1))\n"
    source.write_text(original)
    result = run_lint(native_codegen, project, "--fix", "--format=json", "main.sl")
    assert (result.returncode, result.stderr) == (0, ""), result.stdout
    assert json.loads(result.stdout)["diagnostics"] == []
    assert source.read_text() == original.replace(", triple", "")
    assert not (project / "sigil.lock").exists()


def test_native_lint_fix_marks_comptime_calls_and_preserves_line_endings(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    raw = (
        b"pure fn square(value: int64) -> int64:\r\n"
        b"    return value * value\r\n"
        b"\r\n"
        b"const VALUE = square(2) ** 2\r\n"
        b"fn main() -> None:\r\n"
        b"    print(VALUE)\r\n"
        b"    print(square(3))\r\n"
        b"    for index in 0..1:\r\n"
        b"        print(`{square(4)} {index}`)\r\n"
    )
    source.write_bytes(raw)
    linted = run_lint(native_codegen, tmp_path, "--format=json", source.name)
    assert (linted.returncode, linted.stderr) == (0, "")
    findings = json.loads(linted.stdout)["diagnostics"]
    assert [(item["code"], item["line"]) for item in findings] == [("L0401", 4), ("L0401", 9)]

    fixed = run_lint(native_codegen, tmp_path, "--fix", "--format=json", source.name)
    assert (fixed.returncode, fixed.stderr) == (0, "")
    assert json.loads(fixed.stdout)["diagnostics"] == []
    expected = raw.replace(b"square(2) **", b"(comptime square(2)) **").replace(b"{square(4)}", b"{comptime square(4)}")
    assert source.read_bytes() == expected
