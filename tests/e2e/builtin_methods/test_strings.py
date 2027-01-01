"""String methods, for docs/examples/01-basics/05b-string-methods.sl."""

import pytest

from tests.e2e.builtin_methods.programs import main_program
from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def _prints(*expressions: str) -> list[str]:
    return [f"print({expression})" for expression in expressions]


def test_substring_membership_matches_python(tmp_path) -> None:
    values = ["", "a", "aba", "abaaba", "\0", "a\0b", "b\0", "é😀é", "😀", "e\u0301", "a" * 512, "z" + "a" * 510 + "bc"]
    needles = [*values, "aab", "aabc", "aaxaa", "aaaaab", "😀é", "\0b", "a\0", "aa", "bc"]

    def literals(items):
        return str(items).replace("\\x00", "\\0")

    source = main_program(
        f"let values = {literals(values)}",
        f"let needles = {literals(needles)}",
        "for value in values:",
        "    for needle in needles:",
        "        print(value.contains(needle))",
        "        print(needle in value)",
    )
    expected = "".join(f"{str(q in s).lower()}\n" * 2 for s in values for q in needles)
    run_with_asan(tmp_path, source, expected, optimize=True)


def test_search(tmp_path) -> None:
    run_asan(
        tmp_path,
        main_program(
            "let value = 'h\u00e9llo \\u{1F600} w\u00f6rld'",
            "let empty = ''",
            *_prints(
                "value.contains('llo')",
                "value.contains('\u00f6')",
                "value.contains('lo w')",
                "value.contains('')",
                "empty.contains('')",
                "empty.contains('a')",
                "value.starts_with('h\u00e9')",
                "value.starts_with('\u00e9')",
                "value.starts_with('')",
                "value.ends_with(text='rld')",
                "value.ends_with('h')",
                "empty.ends_with('a')",
                "value.find('h') ?? -1",
                "value.find('w\u00f6') ?? -1",
                "value.find('x') ?? -1",
                "value.find('') ?? -1",
                "empty.find('a') ?? -1",
            ),
            "let repeated = 'aaab'",
            "print(repeated.find('aab') ?? -1)",
        ),
        "true\ntrue\nfalse\ntrue\ntrue\nfalse\ntrue\nfalse\ntrue\ntrue\nfalse\nfalse\n0\n8\n-1\n0\n-1\n1\n",
    )


@pytest.mark.parametrize(
    ("value", "separator", "expected"),
    [
        pytest.param("a,b,c", ",", ["a", "b", "c"], id="parts"),
        pytest.param(",a,,b,", ",", ["", "a", "", "b", ""], id="empty_parts"),
        pytest.param("", ",", [""], id="empty_value"),
        pytest.param("abc", "abc", ["", ""], id="whole_value"),
        pytest.param("abc", "abcd", ["abc"], id="longer_separator"),
        pytest.param("aaaa", "aa", ["", "", ""], id="no_overlap"),
        pytest.param("\u00e9\U0001f600\u00e9\U0001f600", "\u00e9", ["", "\U0001f600", "\U0001f600"], id="unicode"),
        pytest.param("a\\0b\\0", "\\0", ["a", "b", ""], id="nul"),
    ],
)
def test_split_and_join(tmp_path, value: str, separator: str, expected: list[str]) -> None:
    run_asan(
        tmp_path,
        main_program(
            f"let value = '{value}'",
            f"let separator = '{separator}'",
            "let parts = value.split(separator)",
            "for part in parts:",
            "    print(`<{part}> {len(part)}`)",
            "print(separator.join(parts) == value)",
        ),
        "".join(f"<{part}> {len(part)}\n" for part in expected) + "true\n",
    )


def test_replace(tmp_path) -> None:
    run_asan(
        tmp_path,
        main_program(
            "let value = 'aXbXc'",
            *_prints(
                "value.replace('X', '--')",
                "value.replace('X', '')",
                "value.replace(new='\u00e9', old='X')",
                "value.replace('Y', 'Z')",
                "len(value.replace('X', '\u00e9\u00e9'))",
                "value.replace('aXbXc', '') == ''",
                "value",
            ),
            "let repeated = 'aaa'",
            "print(repeated.replace('aa', 'b'))",
            "print(repeated.replace('a', 'aa'))",
            "let nul = 'a\\0b'",
            "print(nul.replace('\\0', '+'))",
            "print(len(nul.replace('b', '\\0')))",
        ),
        "a--b--c\nabc\na\u00e9b\u00e9c\naXbXc\n7\ntrue\naXbXc\nba\naaaaaa\na+b\n3\n",
    )


def test_trim_removes_unicode_white_space(tmp_path) -> None:
    spaces = (
        "\\t\\n\\u{B}\\u{C}\\r \\u{85}\\u{A0}\\u{1680}\\u{2000}\\u{200A}\\u{2028}\\u{2029}\\u{202F}\\u{205F}\\u{3000}"
    )
    run_asan(
        tmp_path,
        main_program(
            f"let value = '{spaces}a  \u00e9{spaces}'",
            f"let blank = '{spaces}'",
            "let kept = '\\u{200B}a\\u{FEFF}\\0'",
            "let empty = ''",
            *_prints(
                "`<{value.trim()}>`",
                "len(value.trim())",
                "`<{blank.trim()}>`",
                "len(kept.trim())",
                "empty.trim() == empty",
            ),
        ),
        "<a  \u00e9>\n4\n<>\n4\ntrue\n",
    )


def test_join(tmp_path) -> None:
    run_asan(
        tmp_path,
        main_program(
            "let separator = ', '",
            "let parts: list[string] = []",
            "print(`<{separator.join(parts)}>`)",
            "parts.append(text(1))",
            "print(separator.join(parts))",
            "parts.append('\u00e9')",
            "parts.append('')",
            "print(`<{separator.join(parts)}>`)",
            "print(len(separator.join(parts)))",
            "let empty = ''",
            "print(empty.join(parts))",
        ),
        "<>\nt1\n<t1, \u00e9, >\n7\nt1\u00e9\n",
    )


def test_receivers_and_arguments(tmp_path) -> None:
    run_asan(
        tmp_path,
        main_program(
            "let value = text(1)",
            "let comma = ','",
            "print(text(2).trim())",
            "print(entry(3).text.replace('t', value))",
            "print(value.replace('1', text(4)).replace('t', 'u').trim())",
            "print(comma.join([text(1), value, 'x']).split(',').len())",
            "let maybe: Option[string] = ` {value} `",
            "print(maybe?.trim() ?? 'none')",
            "print(maybe?.find('1') ?? -1)",
            "print(maybe?.contains(text(1)) ?? false)",
            "let pair: tuple[string, string] = ('1', text(5))",
            "print(value.replace(...pair))",
            "let either = any(value, 'zebra')",
            "print(either.contains('t'))",
            "print(either.replace('z', 'Z'))",
            "print(either.trim())",
            "value.trim()",
            "value.split('t')",
            "const fixed: string = ' c '",
            "print(fixed.trim())",
        ),
        "t2\nt13\nuu4\n3\nt1\n2\ntrue\ntt5\nany(true, false)\nany('t1', 'Zebra')\nany('t1', 'zebra')\nc\n",
    )


@pytest.mark.parametrize("call", ["split('')", "split(empty)", "replace('', 'a')"])
def test_empty_separators_trap(tmp_path, call: str) -> None:
    result = run_program(
        tmp_path, main_program("let empty = ''", "let value = 'ab'", f"value.{call}", "print('unreachable')")
    )

    assert result.returncode == 1
    assert "separator must not be empty" in result.stderr
    assert "unreachable" not in result.stdout
