"""The lint rules and the diagnostic they report."""

from __future__ import annotations

from dataclasses import dataclass

LEVELS = ("allow", "warn", "deny")


@dataclass(frozen=True, slots=True)
class Rule:
    code: str
    name: str
    # The level of a rule that the project does not name.
    default: str = "warn"


# Codes by range: L00xx dead or unused code, L01xx style, L02xx effects, L03xx regions and linear values
# (reserved), L04xx performance, L05xx safety.
UNUSED_VARIABLE = Rule("L0001", "unused-variable")
UNUSED_IMPORT = Rule("L0002", "unused-import")
UNREACHABLE_CODE = Rule("L0003", "unreachable-code")
SHADOWED_VARIABLE = Rule("L0004", "shadowed-variable")
DUPLICATE_MATCH_ARM = Rule("L0005", "duplicate-match-arm")
UNUSED_ALIAS = Rule("L0006", "unused-alias")
PURE_CANDIDATE = Rule("L0201", "pure-candidate", default="allow")
COMPTIME_CANDIDATE = Rule("L0401", "comptime-candidate")
SQL_TEMPLATE = Rule("L0501", "sql-template")
REFERENCE_CYCLE = Rule("L0502", "reference-cycle")
UNCONDITIONAL_RECURSION = Rule("L0503", "unconditional-recursion")
PRINT_IN_SERVER = Rule("L0504", "print-in-server")

RULES = {
    rule.name: rule
    for rule in (
        UNUSED_VARIABLE,
        UNUSED_IMPORT,
        UNREACHABLE_CODE,
        SHADOWED_VARIABLE,
        DUPLICATE_MATCH_ARM,
        UNUSED_ALIAS,
        PURE_CANDIDATE,
        COMPTIME_CANDIDATE,
        SQL_TEMPLATE,
        REFERENCE_CYCLE,
        UNCONDITIONAL_RECURSION,
        PRINT_IN_SERVER,
    )
}


class LintDiagnostic(Exception):
    """A lint finding, or a lint configuration error when `rule` is None, in the shape `src.diagnostics` reads."""

    stage = "lint"

    def __init__(
        self,
        message: str,
        rule: Rule | None,
        line: int | None,
        column: int | None = None,
        end_column: int | None = None,
        *,
        filename: str | None = None,
        severity: str = "warning",
        note: str | None = None,
        help: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.lint_rule = rule
        self.rule = rule.name if rule else None
        self.code = rule.code if rule else None
        self.line = line
        self.column = column
        self.end_line = line if end_column is not None else None
        self.end_column = end_column
        self.filename = filename
        self.severity = severity
        self.note = note
        self.help = help
        self.fix: object = None  # For an unused `from` import name: its import statement and its name node.

    def __str__(self) -> str:
        return self.message
