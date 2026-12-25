"""Patterns of std.formats.regex that the compiler checks.

Coverage program: docs/examples/02-intermediate/30-regular-expressions.sl.
tests/e2e/std_regex/test_native_patterns.py compares the messages with those of the runtime.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.analyzer.regex_patterns import PatternError, check_pattern
from tests.cli.std_modules import analyze


@pytest.mark.parametrize(
    "source",
    [
        "import std.formats.regex as regex\n\nlet found = regex.compile('a(b')\n",
        "import std.formats.regex as regex\n\nlet found = regex.compile(pattern=r'a(b')\n",
        "from std.formats.regex import compile\n\nfn main() -> None:\n    print(compile('a(b').match('a'))\n",
        "from std.formats.regex import compile as made\n\nfn main() -> None:\n    print(made('a(b').match('a'))\n",
    ],
)
def test_a_wrong_literal_is_an_error_of_the_compiler(tmp_path: Path, source: str) -> None:
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, source)
    (error,) = caught.value.exceptions
    assert (error.code, error.message) == (  # type: ignore[attr-defined]
        "E0399",
        "Wrong pattern at position 1: expected a ')' for this '('",
    )


@pytest.mark.parametrize(
    "line",
    [
        "regex.compile(r'^(?<year>\\d{4})-\\p{Lu}[^\\s-]*?$')",
        "regex.parse('a(b')",
        "regex.compile(text)",
        "regex.compile(`a(b{text}`)",
    ],
)
def test_other_calls_have_no_error(tmp_path: Path, line: str) -> None:
    analyze(
        tmp_path,
        f"import std.formats.regex as regex\n\nfn main() -> None:\n    let text = '('\n    let found = {line}\n",
    )


def test_a_program_can_write_the_type_of_a_match(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        "from std.formats.regex import Match, Regex\n\n"
        "fn first(pattern: Regex, text: string) -> string:\n"
        "    let found: Option[Match] = pattern.find(text)\n"
        "    return found is Match ? found.text() : ''\n",
    )


@pytest.mark.parametrize(
    ("pattern", "position"),
    [
        ("*a", 0),
        ("é|+", 2),
        ("a**", 2),
        ("a{2}{3}", 4),
        ("^*", 1),
        ("a{,3}", 1),
        ("a{3,2}", 1),
        ("a)", 1),
        ("a(b", 1),
        ("[a", 0),
        ("[]", 0),
        ("[z-a]", 1),
        (r"[a-\d]", 1),
        (r"(a)\1", 3),
        ("(?<n>a)\\k<n>", 7),
        ("(?=a)", 0),
        ("(?<!a)", 0),
        ("(?P<n>a)", 0),
        ("(?<n>a)(?<n>b)", 7),
        ("a(?i)b", 1),
        (r"\q", 0),
        (r"\p{Xx}", 0),
        (r"\u{d800}", 0),
        ("a{10001}", 0),
        ("()" * 101, 200),
        ("(" * 101 + ")" * 101, 100),
    ],
)
def test_a_mistake_has_a_position(pattern: str, position: int) -> None:
    with pytest.raises(PatternError) as caught:
        check_pattern(pattern)
    assert caught.value.position == position


@pytest.mark.parametrize(
    "pattern", ["", "a{id}", "a{", "{", "}", "]", "a{2", "[a-]", "[-a]", "(?ims)", "(?i)(?m)a", "a{10000}", "(a*)*"]
)
def test_a_plain_character_needs_no_escape(pattern: str) -> None:
    check_pattern(pattern)
