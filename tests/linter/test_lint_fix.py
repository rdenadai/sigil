"""`sigil lint --fix`: drop unused names from a `from` import and keep every other byte."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from src.cli import main as reference_cli
from src.linter import LintDiagnostic, lint_source, scopes
from src.linter.config import LintConfig
from src.linter.fix import fix_imports
from tests.cli.legacy_checks import public_command as sigil

UTIL = (
    "export fn double(value: int32) -> int32:\n    return value * 2\n\n"
    "export fn triple(value: int32) -> int32:\n    return value * 3\n\n"
    "export fn square(value: int32) -> int32:\n    return value * value\n"
)


def fixed(tmp_path: Path, source: str) -> tuple[str, list[str]]:
    (tmp_path / "util.sl").write_text(UTIL)
    path = tmp_path / "main.sl"
    path.write_bytes(source.encode("utf-8"))
    findings = [f for f in lint_source(source, "main.sl", path, LintConfig()) if isinstance(f, LintDiagnostic)]
    result, done = fix_imports(source, findings)
    return result, [str(finding) for finding in done]


@pytest.mark.parametrize(
    ("imports", "expected"),
    [
        ("from util import double, triple, square", "from util import double, square"),
        ("from util import triple, double,  square", "from util import double,  square"),
        ("from util import double, triple, square as sq", "from util import double"),
        ("from util import triple as t, double", "from util import double"),
    ],
)
def test_unused_names_leave_the_import(tmp_path: Path, imports: str, expected: str) -> None:
    uses = "    print(double(1))\n" + ("    print(square(2))\n" if "square" in expected else "")
    source = f"{imports}  # helpers\n\nfn main() -> None:\r\n{uses}"
    result, done = fixed(tmp_path, source)
    assert result == source.replace(imports, expected, 1)
    assert done


def test_an_import_with_no_used_name_is_kept(tmp_path: Path) -> None:
    source = "from util import triple, square\n\nfn main() -> None:\n    print(1)\n"
    assert fixed(tmp_path, source) == (source, [])


def test_fix_rewrites_the_file_and_keeps_its_mode(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "util.sl").write_text(UTIL)
    path = tmp_path / "main.sl"
    path.write_text("from util import double, triple\n\nfn main() -> None:\n    let unused = double(1)\n")
    path.chmod(0o640)

    assert sigil(["lint", "--fix", str(path)]) == 0

    assert path.read_text() == "from util import double\n\nfn main() -> None:\n    let unused = double(1)\n"
    assert os.stat(path).st_mode & 0o777 == 0o640
    output = capsys.readouterr().out
    assert "unused variable `unused`" in output and "triple" not in output
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["main.sl", "util.sl"]


def test_fix_leaves_a_file_that_does_not_compile(tmp_path: Path) -> None:
    (tmp_path / "util.sl").write_text(UTIL)
    path = tmp_path / "main.sl"
    source = "from util import double, triple\n\nfn main() -> None:\n    print(double(missing))\n"
    path.write_text(source)

    assert sigil(["lint", "--fix", str(path)]) == 1
    assert path.read_text() == source


def test_fix_is_not_written_when_the_result_does_not_compile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # A walk that misses the use of `double` stands for any false unused-import finding.
    reference = scopes.NameRules.reference
    monkeypatch.setattr(scopes.NameRules, "reference", lambda self, name: name != "double" and reference(self, name))
    (tmp_path / "util.sl").write_text(UTIL)
    path = tmp_path / "main.sl"
    source = "from util import double, triple\n\nfn main() -> None:\n    print(triple(1) + double(2))\n"
    path.write_text(source)

    assert reference_cli(["lint", "--fix", str(path)]) == 0

    assert path.read_text() == source
    assert "unused import `double`" in capsys.readouterr().out
