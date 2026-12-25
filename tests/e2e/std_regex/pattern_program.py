"""A program that searches with the patterns and the texts of its input, and what Python finds for the same ones."""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

from tests.e2e.native_harness import run_program

# A line has a pattern and a text. In both, a \x01 stands for a new line.
PROGRAM = r"""
import std.files.io as io
import std.formats.regex as regex

fn shown(pattern: regex.Regex, text: string) -> string:
    let parts: list[string] = [`{pattern.match(text)}`]
    for found in pattern.find_all(text):
        let groups: list[string] = []
        for group in found.groups():
            groups.append(`<{group ?? 'None'}>`)
        assert(found.text() == text.slice(found.start(), found.end()))
        assert(found.get(0) == found.text())
        parts.append(`{found.start()}-{found.end()} {' '.join(groups)}`)
    let first = pattern.find(text)
    parts.append(first is regex.Match ? `{first.start()}-{first.end()}` : 'None')
    parts.append(pattern.replace(text, '[$0]'))
    for part in pattern.split(text):
        parts.append(part)
    return '\u{2}'.join(parts)

fn main() -> Result[None, Error]:
    for line in io.stdin().lines():
        let parts = line.replace('\u{1}', '\n').split('\u{2}')
        match regex.parse(parts.get(0)):
            Ok(pattern) => print(shown(pattern, parts.get(1)).replace('\n', '\u{1}'))
            Err(error) => print(`{error.position}: {error.message}`)
    return Ok(None)
"""


def search(tmp_path: Path, cases: Iterable[tuple[str, str]]) -> list[str]:
    """What the program finds for each pattern and text."""
    lines = [f"{pattern}\x02{text}".replace("\n", "\x01") + "\n" for pattern, text in cases]
    result = run_program(tmp_path, PROGRAM, input_data="".join(lines))
    assert result.returncode == 0, result.stderr
    found = result.stdout.removesuffix("\n").split("\n")
    assert len(found) == len(lines), result.stderr
    return [line.replace("\x01", "\n") for line in found]


def python_pattern(pattern: str) -> re.Pattern[str]:
    """The same pattern for Python, where `$` also matches before a new line at the end, and `\\d` is every digit."""
    lines = pattern.startswith("(?") and "m" in pattern[: pattern.index(")")]
    pattern = pattern.replace("(?<", "(?P<").replace(r"\d", "[0-9]")
    return re.compile(pattern if lines else pattern.replace("$", r"\Z"))


def by_python(pattern: str, text: str) -> str:
    """What the program has to print."""
    compiled = python_pattern(pattern)
    found = list(compiled.finditer(text))
    parts = ["true" if found else "false"]
    for match in found:
        groups = " ".join(f"<{group}>" for group in match.groups())
        parts.append(f"{match.start()}-{match.end()} {groups}")
    parts.append(f"{found[0].start()}-{found[0].end()}" if found else "None")
    parts.append(compiled.sub(r"[\g<0>]", text))
    end = 0
    for match in found:
        parts.append(text[end : match.start()])
        end = match.end()
    return "\x02".join([*parts, text[end:]])
