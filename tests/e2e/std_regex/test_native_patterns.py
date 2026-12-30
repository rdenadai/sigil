"""`std.formats.regex` in running programs: published cases, wrong patterns, Unicode, time, and mistakes of a program.

Coverage program: docs/examples/02-intermediate/30-regular-expressions.sl.
"""

from pathlib import Path
from random import Random

import pytest

from src.analyzer.regex_patterns import PatternError, check_pattern
from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan
from tests.e2e.std_regex.pattern_program import PROGRAM, by_python, search
from tests.e2e.std_regex.published_cases import GO, RE2

pytestmark = E2E_SKIP

# The parts of random patterns, of which most are wrong
PARTS = [
    *"()[]{}*+?|\\^$-:a1é,",
    *("(?", "(?<", "(?:", "(?i)", "(?m", "(?P<", "(?=", "(?<!", "[^", "[:", r"\d", r"\p{L}", r"\p{", r"\P{Lu}"),
    *(r"\u{", r"\u{41}", r"\1", r"\k", "{2}", "{2,}", "{,3}", "{5,1}", "{0,3}", "{9999}", "{10001}", "n>", "(?<n>"),
    *(r"\b", r"\n", r"\-", "a-z", "z-a", r"\w-"),
]
# The limits
LARGE = [
    *("(" * 100 + ")" * 100, "(" * 101 + ")" * 101, "()" * 100, "()" * 101, "(?:" * 101 + ")" * 101),
    *("(?:a{100}){100}", "(?:a{100}){99}", "(?:(?:a{1000}){1000}){1000}", "a{0,99999999999999999999}"),
    *("(?:){999999999}", "a{0000000000003}", "a" * 10000, "a" * 10001, "a|" * 3333 + "a", "a|" * 3334 + "a"),
]


def shown(text: str, spans: list[int]) -> str:
    groups = [None if start < 0 else text[start:end] for start, end in zip(spans[2::2], spans[3::2])]
    return f"{spans[0]}-{spans[1]} {' '.join(f'<{group}>' for group in groups)}"


def test_published_cases(tmp_path: Path) -> None:
    found = search(tmp_path, [*((pattern, text) for pattern, text, _ in GO), *RE2])
    for (pattern, text, matches), line in zip(GO, found, strict=False):
        parts = line.split("\x02")
        assert parts[0] == ("true" if matches else "false"), pattern
        assert parts[1 : len(matches) + 1] == [shown(text, spans) for spans in matches], (pattern, text)
    for case, line in zip(RE2, found[len(GO) :], strict=True):
        assert line == by_python(*case), case


def test_the_compiler_and_the_runtime_give_the_same_errors(tmp_path: Path) -> None:
    random = Random(73)
    patterns = [*LARGE, *("".join(random.choices(PARTS, k=random.randint(1, 9))) for _ in range(5000))]
    for pattern, line in zip(patterns, search(tmp_path, [(pattern, "a1é") for pattern in patterns]), strict=True):
        try:
            check_pattern(pattern)
        except PatternError as error:
            assert line == f"{error.position}: {error.message}", pattern
        else:
            assert line.startswith(("true\x02", "false\x02")), (pattern, line)


@pytest.mark.parametrize(
    ("pattern", "text", "found"),
    [
        (r"\w+", "ção e\u0301a ٣_ ²", ["ção", "e\u0301a", "٣_"]),
        (r"\d+", "12 ٣", ["12"]),
        (r"\s", "a\u00a0b\u2003", ["\u00a0", "\u2003"]),
        (r"\p{Lu}+", "aÉB1", ["ÉB"]),
        (r"\P{L}+", "aÉ1 b", ["1 "]),
        (r"[\p{Nd}\p{Sc}]+", "a€٣1", ["€٣1"]),
        (r"[^\p{L}\d]", "a1-", ["-"]),
        ("(?i)straße", "STRASSE STRA\u1e9eE", ["STRA\u1e9eE"]),
        ("(?i)[k-s]+", "\u212aKkſSx", ["\u212aKkſS"]),
        ("(?i)σ+", "Σσς", ["Σσς"]),
        ("(?i)i+", "iIıİ", ["iI"]),
        (r"(?i)\p{Lu}", "a1", ["a"]),
        ("(?i)[^é]", "ÉéE", ["E"]),
        (r"\u{e9}\t\-", "é\t-", ["é\t-"]),
        (r"^a$", "b\na\n", []),
        (r"(?m)^\w$", "b\na\n", ["b", "a"]),
        (r"\Bb\B", "abc b", ["b"]),
    ],
)
def test_what_a_pattern_means(tmp_path: Path, pattern: str, text: str, found: list[str]) -> None:
    (line,) = search(tmp_path, [(pattern, text)])
    parts = line.split("\x02")
    assert [text[slice(*map(int, part.split(" ")[0].split("-")))] for part in parts[1 : 1 + len(found)]] == found
    assert parts[1 + len(found)] == ("None" if not found else parts[1].strip())


SLOW = r"""
import std.formats.regex as regex

fn count(pattern: string, text: string) -> int64:
    return regex.compile(pattern).find_all(text).len()

fn main() -> None:
    let letters = 'a'.repeat(1000000)
    print(count('(a+)+b', letters))
    print(count('(a|aa)+$', letters))
    print(count(r'(\w+)*!', letters))
    print(count(r'\s+$', `{' '.repeat(1000000)}x`))
    # Each of these looks up to the end of the text before it settles for one character.
    print(count('.*b|a', letters))
    print(count(r'\[.*?\]|\[', '['.repeat(1000000)))
    print(regex.compile('a(.*b)?').split(letters).len())
"""


def test_the_time_grows_with_the_text(tmp_path: Path) -> None:
    result = run_program(tmp_path, SLOW, capture_native_output=True, optimize=True)
    assert (result.returncode, result.stdout) == (0, "0\n1\n0\n0\n1000000\n1000000\n1000001\n"), result.stderr


def test_a_search_keeps_the_memory_right(tmp_path: Path) -> None:
    random = Random(730)
    patterns = [*LARGE[:4], *("".join(random.choices(PARTS, k=random.randint(1, 9))) for _ in range(300))]
    cases = [*((pattern, "a1é") for pattern in patterns), *((pattern, text) for pattern, text, _ in GO), *RE2]
    lines = "".join(f"{pattern}\x02{text}".replace("\n", "\x01") + "\n" for pattern, text in cases)
    expected = "\n".join(line.replace("\n", "\x01") for line in search(tmp_path, cases)) + "\n"
    run_with_asan(tmp_path, PROGRAM, expected, input_data=lines)


USES = r"""
import std.formats.regex as regex
from std.formats.regex import Match, Regex

const WORD = regex.compile(r'\w+')

class Route[T]:
    pattern: Regex
    value: T

    fn new(pattern: Regex, value: T):
        self.pattern = pattern
        self.value = value

    pub fn match(self, path: string) -> Option[T]:
        return self.pattern.match(path) ? self.value : None

fn last(text: string) -> Option[Match]:
    let found = WORD.find_all(text)
    return found.len() > 0 ? found.get(found.len() - 1) : None

async fn later(pattern: Regex) -> string:
    return pattern.replace('olá mundo', '<$0>')

async fn main() -> None:
    let route = Route(regex.compile(r'^/users/(?<id>\d+)(/edit)?$'), 7)
    print(route.match('/users/42'))
    print(route.match('/users/x'))
    let found = route.pattern.find('/users/42')
    if found is Match:
        let id: int64 = 1
        print(found.get(id) == found.get('id'))
        print(found.groups())
    print(last('the last word')?.text() ?? 'none')
    print(last('')?.text() ?? 'none')
    print(await later(WORD))
    print(comptime(regex.compile(r'\d').match('a1')))
    print(regex.compile('(a)|b').replace('abé', '$1$1${1}.US$ $$1'))
"""


def test_a_regex_is_a_value_as_any_other(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        USES,
        "7\nNone\ntrue\n[42, None]\nword\nnone\n<olá> <mundo>\ntrue\naaa.US$ $1.US$ $1é\n",
    )


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("regex.compile(wrong)", "regex.compile: expected a ')' for this '(' (position 0)"),
        ("regex.compile('(a)').find('a')?.get(2)", "Match.get: the pattern has no group '2'"),
        ("regex.compile('(a)').find('a')?.get(-1)", "Match.get: the pattern has no group '-1'"),
        ("regex.compile('(a)').find('a')?.get('year')", "Match.get: the pattern has no group 'year'"),
        ("regex.compile('(a)').replace('', '$2')", "Regex.replace: the pattern has no group '2'"),
        ("regex.compile('(a)').replace('', '${year}')", "Regex.replace: the pattern has no group 'year'"),
        ("regex.compile('(a)').replace('', '${1')", "Regex.replace: the pattern has no group '1'"),
        ("regex.compile('(a)').replace('', '${}')", "Regex.replace: the pattern has no group ''"),
    ],
)
def test_a_mistake_in_the_program_ends_it(tmp_path: Path, line: str, message: str) -> None:
    source = f"import std.formats.regex as regex\n\nfn main() -> None:\n    let wrong = '(' \n    print({line})\n"
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.returncode, result.stdout, result.stderr) == (1, "", f"Runtime error: {message}\n")


def test_groups_and_scalar_offsets_across_match_blocks(tmp_path: Path) -> None:
    source = r"""
import std.formats.regex as regex

fn main() -> None:
    let found = regex.compile('(a)?é').find_all('aéé'.repeat(64))
    print(found.len())
    for index in [0, 63, 64, 127]:
        let hit = found.get(index)
        print(`{hit.start()} {hit.end()} {hit.text()} {hit.get(1)}`)
"""
    run_with_asan(tmp_path, source, "128\n0 2 aé a\n95 96 é None\n96 98 aé a\n191 192 é None\n")
