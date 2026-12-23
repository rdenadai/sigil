"""Lint levels from the `[lint]` table of `sigil.toml`, and `# sigil-lint: allow(...)` suppression comments."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field

from src.linter.rules import LEVELS, RULES, LintDiagnostic

CONFIG_CODE = "lint-config"
_SECTION = re.compile(r"\s*\[\s*([^\]]*?)\s*\]")
# `lint = ...` or `lint.<key> = ...` outside any table; group 1 is the key, empty for `lint =`.
_LINT_KEY = re.compile(r"\s*lint(?:\.([\w-]+))?\s*=")
_KEY = re.compile(r"\s*([\w-]+)\s*=")
_ANY_KEY = re.compile(r"\s*[\w.\"'-]+\s*=")
_SUPPRESSION = re.compile(r"#\s*sigil-lint:\s*allow\(([^)]*)\)")


@dataclass(frozen=True, slots=True)
class LintConfig:
    levels: dict[str, str] = field(default_factory=dict)

    def level(self, rule: str | None) -> str:
        return self.levels.get(rule or "") or (RULES[rule].default if rule in RULES else "warn")


def parse_config(text: str, manifest: str) -> tuple[LintConfig, list[LintDiagnostic]]:
    """Read the `[lint]` table of a manifest; every problem is an error that points into the manifest."""
    # find_project() has already rejected a manifest that is not valid TOML.
    table = tomllib.loads(text).get("lint", {})
    if not isinstance(table, dict):
        return LintConfig(), [_config_error("[lint] must be a table", text, manifest, "lint")]
    errors = []
    levels: dict[str, str] = {}
    for key, names in table.items():
        if key not in LEVELS:
            errors.append(_config_error(f"unknown [lint] key '{key}'; use allow, warn, or deny", text, manifest, key))
            continue
        if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
            errors.append(_config_error(f"[lint] {key} must be a list of rule names", text, manifest, key))
            continue
        for name in names:
            if name not in RULES:
                errors.append(_config_error(f"unknown lint rule '{name}'", text, manifest, name, key))
            elif name in levels and levels[name] != key:
                errors.append(
                    _config_error(f"lint rule '{name}' is in both {levels[name]} and {key}", text, manifest, name, key)
                )
            else:
                levels[name] = key
    return LintConfig(levels), errors


def _config_error(message: str, text: str, manifest: str, needle: str, key: str | None = None):
    line, column, end = _position(text, needle, key)
    error = LintDiagnostic(message, None, line, column, end, filename=manifest, severity="error")
    error.code = CONFIG_CODE
    return error


def _position(text: str, needle: str, key: str | None) -> tuple[int | None, int | None, int | None]:
    """Locate `needle` in the lint configuration; tomllib reports no positions.

    With `key`, `needle` is a rule name searched in quotes inside that key's list. Without it, `needle` is a key or
    `lint` itself. The configuration may be a `[lint]` table, `[lint.<key>]` subtables, dotted `lint.<key> = ...`
    keys, or an inline `lint = { ... }`. Falls back to the first lint table header.
    """
    header = None
    root = True  # Before the first table header, where dotted `lint.<key>` keys live.
    in_lint = False
    current = None  # The key whose value the line continues.
    for number, line in enumerate(text.splitlines(), 1):
        start = None  # Where on this line the searched key's value may begin.
        if heading := _SECTION.match(line):
            root = False
            section = heading.group(1)
            in_lint = section == "lint" or section.startswith("lint.")
            current = section[len("lint.") :] if section.startswith("lint.") else None
            if in_lint and header is None:
                header = number, len(line) - len(line.lstrip()) + 1, len(line.rstrip()) + 1
            if in_lint and key is None and current == needle:
                column = line.index(needle, line.index("lint."))
                return number, column + 1, column + 1 + len(needle)
            continue
        pattern = _LINT_KEY if root else _KEY if in_lint else None
        if pattern is not None and (found := pattern.match(line)):
            in_lint = True
            current = found.group(1)
            if key is None and needle == (current or "lint"):
                column = found.start(1) if current else line.index("lint")
                return number, column + 1, column + 1 + len(needle)
            if current is not None and current == key:
                start = found.end()
            elif current is None and (inline := re.search(rf"\b{re.escape(key or needle)}\s*=", line)):
                # A key of an inline `lint = { ... }`.
                if key is None:
                    return number, inline.start() + 1, inline.start() + 1 + len(needle)
                start = inline.end()
        elif root and _ANY_KEY.match(line):
            in_lint = False
        elif in_lint and current == key:
            start = 0
        if key is None or start is None:
            continue
        for candidate in (f'"{needle}"', f"'{needle}'"):
            column = line.find(candidate, start)
            if column >= 0:
                return number, column + 1, column + 1 + len(candidate)
    return header or (None, None, None)


def suppressions(source_lines: list[str]) -> dict[int, set[str]]:
    """Map each line to the rules its suppression comments allow.

    A comment alone on its line applies to the next line; a comment after code applies to its own line.
    """
    allowed: dict[int, set[str]] = {}
    for number, line in enumerate(source_lines, 1):
        start = _comment_start(line)
        if start is None or not (found := _SUPPRESSION.match(line, start)):
            continue
        names = {name.strip() for name in found.group(1).split(",") if name.strip()}
        target = number + 1 if not line[:start].strip() else number
        allowed.setdefault(target, set()).update(names)
    return allowed


def _comment_start(line: str) -> int | None:
    """The index of the `#` that starts a comment, skipping `#` inside string, char, and template literals."""
    quote = None
    escaped = False
    for index, character in enumerate(line):
        if quote is not None:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == quote:
                quote = None
        elif character in "'\"`":
            quote = character
        elif character == "#":
            return index
    return None
