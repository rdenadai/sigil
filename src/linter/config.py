"""Lint levels from the `[lint]` table of `sigil.toml`, and `# sigil-lint: allow(...)` suppression comments."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field

from src.linter.rules import LEVELS, RULES, LintDiagnostic

CONFIG_CODE = "lint-config"
_SECTION = re.compile(r"\s*\[\s*([^\]]*?)\s*\]")
_SUPPRESSION = re.compile(r"#\s*sigil-lint:\s*allow\(([^)]*)\)")


@dataclass(frozen=True, slots=True)
class LintConfig:
    levels: dict[str, str] = field(default_factory=dict)

    def level(self, rule: str | None) -> str:
        return self.levels.get(rule or "", "warn")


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


def _config_error(message: str, text: str, manifest: str, needle: str | None, key: str | None = None):
    line, column, end = _position(text, needle, key)
    error = LintDiagnostic(message, None, line, column, end, filename=manifest, severity="error")
    error.code = CONFIG_CODE
    return error


def _position(text: str, needle: str | None, key: str | None) -> tuple[int | None, int | None, int | None]:
    """Find `needle` in the `[lint]` table, quoted and after `key =` when `key` is given; tomllib has no positions.

    Falls back to the table header.
    """
    section = None
    header = None
    in_key = key is None
    candidates = [f'"{needle}"', f"'{needle}'"] if key is not None else [needle] if needle else []
    for number, line in enumerate(text.splitlines(), 1):
        if heading := _SECTION.match(line):
            section = heading.group(1)
            if section == "lint":
                header = number, len(line) - len(line.lstrip()) + 1, len(line.rstrip()) + 1
            continue
        if section != "lint":
            continue
        if key is not None and re.match(rf"\s*{re.escape(key)}\s*=", line):
            in_key = True
        for candidate in candidates if in_key else ():
            column = line.find(candidate)
            if column >= 0:
                return number, column + 1, column + 1 + len(candidate)
    if header is None and needle is not None:
        # `lint = 3` outside any table.
        for number, line in enumerate(text.splitlines(), 1):
            if found := re.match(rf"\s*{re.escape(needle)}\s*=", line):
                return number, found.start() + 1, found.end()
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
