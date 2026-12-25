"""`json.parse_value` over the cases of JSONTestSuite, numbers, and texts that end too early.

Coverage program: docs/examples/02-intermediate/27-json.sl.
"""

from __future__ import annotations

import json
import math
import random
import struct
from pathlib import Path

import pytest

from tests.e2e.std_json.programs import read_all
from tests.e2e.std_json.suite_cases import CASES
from tests.e2e.native_harness import E2E_SKIP

pytestmark = [pytest.mark.e2e, E2E_SKIP]

# The standard allows a repeated key, and std.formats.json does not: two readers would see two different documents.
REPEATED_KEYS = {"y_object_duplicated_key", "y_object_duplicated_key_and_value"}
# What std.formats.json does with the texts that the standard leaves to the reader. It refuses all others.
ACCEPTED = {"i_number_double_huge_neg_exp": "[0.0]", "i_number_real_underflow": "[0.0]"}


def as_python(text: str) -> object:
    """The value of a JSON text, with a float as its bits: 0.0 is not -0.0, and 1 is not 1.0."""
    return json.loads(text, parse_float=lambda number: ("float", struct.pack("d", float(number))))


def test_the_cases_of_json_test_suite(tmp_path: Path) -> None:
    answers = read_all(tmp_path, CASES)
    for name, (kind, text) in answers.items():
        accepted = (name.startswith("y_") and name not in REPEATED_KEYS) or name in ACCEPTED
        assert (kind == "ok") == accepted, (name, CASES[name], text)
        if accepted:
            assert as_python(text) == as_python(CASES[name].decode()), name
        elif "not valid UTF-8" not in text:
            assert text.startswith("line "), (name, text)
    assert {name: answers[name][1] for name in ACCEPTED} == ACCEPTED
    assert all("is there twice" in answers[name][1] for name in REPEATED_KEYS)


def test_integers_at_the_limits(tmp_path: Path) -> None:
    largest = 2**63 - 1
    good = [0, largest, -largest - 1, largest - 9, -largest, 922337203685477580, -922337203685477580, 10**18, -(10**18)]
    bad = [largest + 1, -largest - 2, 2**64, -(2**64), 10**19, 9223372036854775810, 92233720368547758070, 10**400]
    cases = {f"good{index}": str(number).encode() for index, number in enumerate(good)}
    cases |= {f"bad{index}": str(number).encode() for index, number in enumerate(bad)}
    answers = read_all(tmp_path, cases)
    for index, number in enumerate(good):
        assert answers[f"good{index}"] == ("ok", str(number))
    for index, number in enumerate(bad):
        assert answers[f"bad{index}"] == ("error", "line 1, column 1: an int64 cannot hold this number"), number


def test_floats_are_the_nearest_ones(tmp_path: Path) -> None:
    source = random.Random(63)
    texts = """0.0 -0.0 1.5 2.0 1e0 1E5 1e+5 1e-5 0e0 0e999 -0e-999 0.1 0.30000000000000004 9007199254740991.0
        9007199254740992.0 9007199254740993.0 9007199254740992e1 9007199254740991e22 9007199254740991e-22 1e22 1e23 1e-22
        1e-23 123456789012345678.5 9223372036854775807.0 9223372036854775808.0 1e19 1.7976931348623157e308
        1.7976931348623158e308 2.2250738585072014e-308 2.2250738585072011e-308 5e-324 3e-324 2e-324 -1e-400 1e-1000000
        8.41e21 7.0e-10 0.000001 4.35 0.5e-323""".split()
    texts += [
        f"0.{'0' * 400}1",
        f"0.{'0' * 400}1e401",
        f"1{'0' * 400}e-400",
        f"{'9' * 40}.{'9' * 40}",
        "1e00000000000005",
    ]
    for _ in range(1500):
        value = struct.unpack("d", source.randbytes(8))[0]
        if math.isfinite(value):
            texts.append(repr(value) if "." in repr(value) or "e" in repr(value) else f"{value}.0")
        digits = "".join(source.choices("0123456789", k=source.randint(1, 20)))
        texts.append(f"{source.choice(['', '-'])}{source.randint(0, 99)}.{digits}e{source.randint(-30, 30)}")
    [(kind, text)] = read_all(tmp_path, {"numbers": f"[{','.join(texts)}]".encode()}).values()
    assert kind == "ok", text
    for number, written in zip(texts, text[1:-1].split(","), strict=True):
        assert as_python(written) == as_python(number), (number, written)


def test_a_float_that_is_too_large(tmp_path: Path) -> None:
    texts = ["1e309", "-1e309", "1.7976931348623159e308", "1e99999999999999999999", f"1{'0' * 309}.5", "0.001e312"]
    answers = read_all(tmp_path, {f"case{index}": text.encode() for index, text in enumerate(texts)})
    assert set(answers.values()) == {("error", "line 1, column 1: a float64 cannot hold this number")}


def test_characters_and_escapes(tmp_path: Path) -> None:
    points = [
        0,
        1,
        0x1F,
        0x22,
        0x5C,
        0x7F,
        0x80,
        0x7FF,
        0x800,
        0xD7FF,
        0xE000,
        0xFFFD,
        0xFFFF,
        0x10000,
        0x1F600,
        0x10FFFF,
    ]
    text = "".join(map(chr, points))
    escaped = "".join(
        f"\\u{unit:04x}" for unit in struct.unpack(f">{len(text.encode('utf-16-be')) // 2}H", text.encode("utf-16-be"))
    )
    cases = {
        "escaped": f'"{escaped}"'.encode(),
        "upper": f'"{escaped.upper().replace("U", "u")}"'.encode(),
        "written": json.dumps(text, ensure_ascii=False).encode(),
        "short": rb'"\"\\\/\b\f\n\r\t"',
    }
    answers = read_all(tmp_path, cases)
    for name, content in cases.items():
        kind, written = answers[name]
        assert (kind, json.loads(written)) == ("ok", json.loads(content)), name
    # Only what has to be escaped is escaped.
    assert answers["short"][1] == r'"\"\\/\b\f\n\r\t"'
    assert answers["written"][1] == cases["written"].decode().replace("\\u001f", "\\u001F")


MESSAGES = {
    '{"a": 1,\n "b": 2,\n "é😀": [1 "x"]}': "line 3, column 11: expected ',' or ']' but got a text",
    '{"a": 1\r\n"b"': "line 2, column 1: expected ',' or '}' but got a text",
    "{'a': 1}": "line 1, column 2: expected a text or '}' but got a single quote",
    '{"a": 1,}': "line 1, column 9: expected a text but got '}'",
    '{"a" 1}': "line 1, column 6: expected ':' but got a number",
    '{"a": 1, "b": {"a": 2, "a": 3}}': 'line 1, column 24: the key "a" is there twice',
    "[1, NaN]": "line 1, column 5: expected a value but got 'NaN'",
    "[1] 2": "line 1, column 5: expected the end of the text but got a number",
    "[-01]": "line 1, column 3: a number cannot start with 0 and another digit",
    "": "line 1, column 1: expected a value but got the end of the text",
    "\ufeff{}": "line 1, column 1: expected a value but got a byte order mark",
    '"a\nb"': "line 1, column 3: a text cannot have U+000A, only its escape",
    r'"\ud800x"': r"line 1, column 2: half of a pair of \u escapes, which is no character",
    r'"\u12"': r"line 1, column 6: expected 4 hexadecimal digits after \u but got a double quote",
    '["abc': "line 1, column 2: a text that does not end",
}


def test_messages_have_the_place(tmp_path: Path) -> None:
    answers = read_all(tmp_path, {f"case{index:02}": text.encode() for index, text in enumerate(MESSAGES)})
    assert [text for _, text in answers.values()] == list(MESSAGES.values())


def test_a_text_that_ends_too_early(tmp_path: Path) -> None:
    """Under AddressSanitizer: every error drops the part of the value that was read."""
    text = r'{"a": [1, {"b": ["text", "\u00e9\n", [[2.5, 1e400, -0.25e-7], {}], null]}, true], "c": {"d": "end"}}'
    text = text.replace("1e400", "3e4")
    cases = {f"case{end:03}": text[:end].encode() for end in range(len(text))}
    # The same text with one character that is wrong at each place outside of the texts
    cases |= {f"wrong{end:03}": f"{text[:end]}?{text[end:]}".encode() for end in range(len(text))}
    answers = read_all(tmp_path, cases)
    assert {kind for name, (kind, _) in answers.items() if name.startswith("case")} == {"error"}
    for end in range(len(text)):
        kind, answer = answers[f"wrong{end:03}"]
        try:
            expected = json.loads(cases[f"wrong{end:03}"])
        except ValueError:
            assert kind == "error" and answer.startswith("line 1, column "), (end, answer)
        else:
            assert (kind, json.loads(answer)) == ("ok", expected), end


def test_levels(tmp_path: Path) -> None:
    def nested(levels: int, start: str, end: str) -> bytes:
        return f"{start * levels}1{end * levels}".encode()

    answers = read_all(
        tmp_path,
        {
            "lists": nested(128, "[", "]"),
            "maps": nested(128, '{"a":', "}"),
            "lists_over": nested(129, "[", "]"),
            "maps_over": nested(129, '{"a":', "}"),
            "beside": f"[{','.join(['[[[]]]'] * 300)}]".encode(),
        },
    )
    assert [answers[name][0] for name in ("lists", "maps", "beside")] == ["ok"] * 3
    assert answers["lists_over"][1] == "line 1, column 129: more than 128 values inside each other"
    assert answers["maps_over"][1] == "line 1, column 641: more than 128 values inside each other"
