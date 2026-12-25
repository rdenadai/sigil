"""The rule reference-cycle: two objects that one function makes refer to each other.

Coverage program: docs/examples/02-intermediate/11e-weak-references.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.linter import LintDiagnostic, lint_source
from src.linter.config import LintConfig

FOLDER = """from std.language.weak import Weak

class Folder:
    pub parent: Option[Folder] = None
    pub above: Weak[Folder] = Weak[Folder]()
    pub children: list[Folder] = []
    pub named: map[string, Folder] = {}

fn change(a: Folder, b: Folder, choice: bool) -> None:
"""


def findings(tmp_path: Path, body: str) -> list[LintDiagnostic]:
    source = FOLDER + "".join(f"    {line}\n" for line in body.splitlines())
    path = tmp_path / "main.sl"
    path.write_text(source)
    found = lint_source(source, "main.sl", path, LintConfig())
    assert all(isinstance(finding, LintDiagnostic) for finding in found), found
    return [finding for finding in found if finding.rule == "reference-cycle"]  # type: ignore[attr-defined]


def test_the_second_write_is_reported_with_the_field_to_change(tmp_path: Path) -> None:
    [finding] = findings(tmp_path, "a.children.append(b)\nb.parent := a")
    assert (str(finding), finding.code, finding.line, finding.column, finding.end_column) == (
        "`b` and `a` refer to each other, so neither is ever freed",
        "L0502",
        11,
        5,
        13,
    )
    assert finding.help == "Give `parent` the type `Weak[Folder]`, and write `b.parent := Weak(a)`"


@pytest.mark.parametrize(
    ("body", "help_text"),
    [
        ("b.parent := a\na.named.set('b', b)", "Give `parent` the type `Weak[Folder]`"),
        ("a.children.append(b)\nb.children.append(a)", "Let `children` hold values of the type `Weak[Folder]`"),
        ("a.parent := a", "write `a.parent := Weak(a)`"),
        ("for c in [b]:\n    c.parent := a\n    a.children.append(c)", "write `c.parent := Weak(a)`"),
        ("a.parent := b\nif choice:\n    b.parent := a", "write `b.parent := Weak(a)`"),
    ],
)
def test_other_cycles_are_reported(tmp_path: Path, body: str, help_text: str) -> None:
    [finding] = findings(tmp_path, body)
    assert help_text in str(finding.help)


@pytest.mark.parametrize(
    "body",
    [
        "a.children.append(b)\nb.above := Weak(a)",
        "if choice:\n    a.parent := b\nelse:\n    b.parent := a",
        "for c in [b]:\n    c.parent := a\na.children.append(b)",
        "a.parent := b\nb.parent := a\nb.parent := None",
        "a.children.append(b)\nb.parent := a\na.children.clear()",
        "let last = a\nlast.parent := b\nlast := b\nb.parent := last.parent\nb.children.append(a)",
        "a.parent := b\nlet undo = lambda => b.children.append(a)\nundo()",
        # `a.parent` is another object than `a`.
        "a.children.append(b)\nif a.parent is Folder:\n    print(1)\nb.children.append(Folder())",
    ],
)
def test_code_without_a_sure_cycle_is_left_alone(tmp_path: Path, body: str) -> None:
    assert findings(tmp_path, body) == []


def test_a_method_can_make_a_cycle_with_self(tmp_path: Path) -> None:
    source = FOLDER.split("fn change", 1)[0] + (
        "    pub fn add(self, child: Folder) -> None:\n"
        "        self.children.append(child)\n"
        "        child.parent := self\n"
    )
    path = tmp_path / "main.sl"
    path.write_text(source)
    [finding] = lint_source(source, "main.sl", path, LintConfig())
    assert str(finding) == "`child` and `self` refer to each other, so neither is ever freed"
    allowed = source.replace("child.parent := self", "child.parent := self  # sigil-lint: allow(reference-cycle)")
    assert lint_source(allowed, "main.sl", path, LintConfig()) == []
