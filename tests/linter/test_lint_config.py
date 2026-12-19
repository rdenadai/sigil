"""Lint levels from `[lint]` in `sigil.toml`, and suppression comments."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.linter import lint_source
from src.linter.config import LintConfig, parse_config, suppressions

MANIFEST = '[package]\nname = "demo"\n\n'


def test_levels_come_from_the_lint_table() -> None:
    text = MANIFEST + '[lint]\nallow = ["shadowed-variable"]\ndeny = ["unused-import", "unreachable-code"]\n'
    config, errors = parse_config(text, "sigil.toml")
    assert errors == []
    assert config.levels == {
        "shadowed-variable": "allow",
        "unused-import": "deny",
        "unreachable-code": "deny",
    }


def test_unknown_rule_is_an_error_at_its_position() -> None:
    text = MANIFEST + '[lint]\nwarn = ["unused-variable", "unused-thing"]\n'
    _, [error] = parse_config(text, "sigil.toml")
    assert str(error) == "unknown lint rule 'unused-thing'"
    assert (error.filename, error.line, error.column, error.end_column) == ("sigil.toml", 5, 28, 42)
    assert (error.code, error.severity, error.rule) == ("lint-config", "error", None)


def test_bad_keys_shapes_and_conflicts_are_errors() -> None:
    text = MANIFEST + '[lint]\nignore = ["unused-variable"]\ndeny = "unused-import"\nallow = ["unused-variable"]\n'
    text += 'warn = ["unused-variable"]\n'
    _, errors = parse_config(text, "sigil.toml")
    assert [str(error) for error in errors] == [
        "unknown [lint] key 'ignore'; use allow, warn, or deny",
        "[lint] deny must be a list of rule names",
        "lint rule 'unused-variable' is in both allow and warn",
    ]
    assert [error.line for error in errors] == [5, 6, 8]


def test_a_lint_key_that_is_not_a_table_points_at_the_key() -> None:
    _, [error] = parse_config("lint = 3\n" + MANIFEST, "sigil.toml")
    assert (str(error), error.line, error.column) == ("[lint] must be a table", 1, 1)


@pytest.mark.parametrize(
    ("lint", "position"),
    [
        ('lint = { deny = ["unused-thing"] }\n', (1, 18)),
        ('lint.deny = ["unused-thing"]\n', (1, 14)),
        ('lint.deny = [\n    "unused-variable",\n    "unused-thing",\n]\n', (3, 5)),
    ],
)
def test_unknown_rule_in_inline_and_dotted_tables_is_located(lint: str, position: tuple[int, int]) -> None:
    _, [error] = parse_config(lint + MANIFEST, "sigil.toml")
    assert (str(error), error.line, error.column) == ("unknown lint rule 'unused-thing'", *position)


def test_an_unknown_key_of_an_inline_lint_table_is_located() -> None:
    _, [error] = parse_config("lint = { ignore = [] }\n" + MANIFEST, "sigil.toml")
    assert (error.line, error.column, error.end_column) == (1, 10, 16)


def test_a_lint_subtable_is_located_at_its_header() -> None:
    _, [error] = parse_config(MANIFEST + '[lint.deny]\nrules = ["unused-variable"]\n', "sigil.toml")
    assert (str(error), error.line, error.column) == ("[lint] deny must be a list of rule names", 4, 7)


def test_a_rule_name_is_not_located_in_a_later_key() -> None:
    text = MANIFEST + '[lint]\nwarn = ["unused-variable"]\nallow = ["unused-thing"]\ndeny = ["unused-thing"]\n'
    _, errors = parse_config(text, "sigil.toml")
    assert [(str(error), error.line) for error in errors] == [
        ("unknown lint rule 'unused-thing'", 6),
        ("unknown lint rule 'unused-thing'", 7),
    ]


def test_a_manifest_without_a_lint_table_keeps_the_defaults() -> None:
    config, errors = parse_config(MANIFEST, "sigil.toml")
    assert (config, errors) == (LintConfig(), [])


def test_suppression_on_its_own_line_covers_the_next_line_and_at_the_end_its_own() -> None:
    lines = [
        "fn main() -> None:",
        "    # sigil-lint: allow(unused-variable)",
        "    let a = 1",
        "    let b = 2  # sigil-lint: allow(unused-variable, shadowed-variable) kept for later",
        "    let c = '# sigil-lint: allow(unused-variable)'",
    ]
    assert suppressions(lines) == {3: {"unused-variable"}, 4: {"unused-variable", "shadowed-variable"}}


def test_suppressed_findings_are_dropped(tmp_path: Path) -> None:
    source = (
        "fn main() -> None:\n"
        "    # sigil-lint: allow(unused-variable)\n"
        "    let a = 1\n"
        "    let b = 2  # sigil-lint: allow(unused-variable)\n"
        "    let c = 3  # sigil-lint: allow(shadowed-variable)\n"
        "    # sigil-lint: allow(unused-variable)\n\n"
        "    let d = 4\n"
    )
    path = tmp_path / "main.sl"
    path.write_text(source)
    findings = lint_source(source, "main.sl", path, LintConfig())
    assert [finding.line for finding in findings] == [5, 8]  # type: ignore[attr-defined]


def test_levels_drop_or_promote_findings(tmp_path: Path) -> None:
    source = "fn main() -> None:\n    let a = 1\n    return\n    print(2)\n"
    path = tmp_path / "main.sl"
    path.write_text(source)
    config = LintConfig({"unused-variable": "allow", "unreachable-code": "deny"})
    [finding] = lint_source(source, "main.sl", path, config)
    assert (finding.rule, finding.severity) == ("unreachable-code", "error")  # type: ignore[attr-defined]
