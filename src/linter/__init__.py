"""The built-in linter: `sigil lint`."""

from src.linter.command import lint_source, run_lint
from src.linter.rules import RULES, LintDiagnostic

__all__ = ["RULES", "LintDiagnostic", "lint_source", "run_lint"]
