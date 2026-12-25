"""What `csv.parse`, `parse_rows`, `read`, and `read_rows` accept, and the place of each error.

Coverage program: docs/examples/02-intermediate/29-csv.sl.
"""

from __future__ import annotations

import csv
import io
import random
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.std_csv.programs import build_reader, read_all
from tests.e2e.std_csv.spectrum_cases import CASES, LOCATION_COORDINATES

pytestmark = [pytest.mark.e2e, E2E_SKIP]

OPEN = "this quote is never closed"
AFTER = "text after the closing quote"
INSIDE = "a quote inside a field that does not start with one"


@pytest.fixture(scope="module")
def reader(tmp_path_factory: pytest.TempPathFactory) -> list[Path]:
    return build_reader(tmp_path_factory.mktemp("reader"))


def without_cr(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    """`lines()` takes the end of a line away, so the lazy form cannot keep the `\\r` of one inside a field."""
    return [{name: value.replace("\r\n", "\n") for name, value in row.items()} for row in rows]


def test_csv_spectrum(reader: list[Path], tmp_path: Path) -> None:
    found = read_all(reader, tmp_path, [*(text for text, _ in CASES.values()), LOCATION_COORDINATES])
    for (name, (_, expected)), (rows, maps, lazy_rows, lazy_maps) in zip(CASES.items(), found, strict=False):
        names = list(expected[0])
        assert maps == expected, name
        assert rows == [names, *(list(row.values()) for row in expected)], name
        assert lazy_maps == without_cr(expected), name
        assert lazy_rows == [names, *(list(row.values()) for row in without_cr(expected))], name
    message = f"line 2, column 22: {INSIDE}"
    assert found[-1] == [f"!2:22:{message}"] * 2 + [f"!csv:{message}"] * 2


def test_rows_of_every_form(reader: list[Path], tmp_path: Path) -> None:
    cases: list[tuple[str, list[list[str]]]] = [
        ("", []),
        ("\n\r\n\n", []),
        ("\ufeff", []),
        ("\ufeffa,b\n", [["a", "b"]]),
        ('\ufeff"a",b\n', [["a", "b"]]),
        ("a\n\ufeffb", [["a"], ["\ufeffb"]]),
        ('""', [[""]]),
        (",", [["", ""]]),
        (" a , b ", [[" a ", " b "]]),
        ("a\n\n\r\nb,c\r\n\r\n", [["a"], ["b", "c"]]),
        ("a\rb,c", [["a\rb", "c"]]),
        ('"a\n\nb",c\n\nd', [["a\n\nb", "c"], ["d"]]),
        ('"""",""""""', [['"', '""']]),
        ('"a,b","c""\n""d"', [["a,b", 'c"\n"d']]),
        ("a\x00b,\u00e9\U0001f600", [["a\x00b", "\u00e9\U0001f600"]]),
    ]
    found = read_all(reader, tmp_path, [text for text, _ in cases])
    for (text, expected), (rows, _, lazy_rows, _) in zip(cases, found, strict=True):
        assert (rows, lazy_rows) == (expected, expected), repr(text)


def test_errors_and_their_places(reader: list[Path], tmp_path: Path) -> None:
    # The errors of a row come from all four functions.
    rows = [
        ('a\n"b', 2, 1, OPEN),
        ('a\nb,"c\n\nd""', 2, 3, OPEN),
        ('\u00e9\u00e9,"', 1, 4, OPEN),
        ('a\n"b" ', 2, 4, AFTER),
        ('a\n"b\nc\u00e9"d\n', 3, 4, AFTER),
        ('a\r\n\r\n"b"\r', None, None, None),
        ('a\nb"', 2, 2, INSIDE),
        ('a\n\n\u00e9 "b"', 3, 3, INSIDE),
        ('\ufeffa"', 1, 2, INSIDE),
    ]
    found = read_all(reader, tmp_path, [text for text, *_ in rows])
    for (text, line, column, message), answers in zip(rows, found, strict=True):
        if line is None:
            assert answers[0] == answers[2] == [["a"], ["b"]]
            continue
        full = f"line {line}, column {column}: {message}"
        assert answers == [f"!{line}:{column}:{full}"] * 2 + [f"!csv:{full}"] * 2, repr(text)


def test_errors_of_names(reader: list[Path], tmp_path: Path) -> None:
    cases = [
        ("a,b\n1\n", 2, "expected 2 fields but got 1"),
        ("a\n1\n\n1,2\n", 4, "expected 1 field but got 2"),
        ('a,b\n"1\n2",3\n4\n', 4, "expected 2 fields but got 1"),
        ('a,b\n"1\n\n2",3,4\n', 2, "expected 2 fields but got 3"),
        ("a,b,a\n", 1, "the name 'a' is there twice"),
        ("\n\na,a\n", 3, "the name 'a' is there twice"),
    ]
    found = read_all(reader, tmp_path, [text for text, *_ in cases])
    for (text, line, message), (rows, maps, lazy_rows, lazy_maps) in zip(cases, found, strict=True):
        full = f"line {line}, column 1: {message}"
        assert (maps, lazy_maps) == (f"!{line}:1:{full}", f"!csv:{full}"), repr(text)
        assert rows == lazy_rows and isinstance(rows, list), repr(text)


@pytest.mark.parametrize("delimiter", [";", "\t", "\u00e9", "\U0001f600", " ", "\u00ea"])
def test_delimiters(reader: list[Path], tmp_path: Path, delimiter: str) -> None:
    # The last two texts have the first bytes of some of these delimiters, but not the whole one.
    texts = [f'a{delimiter}"b{delimiter}""c"{delimiter}\n', f"\u00e8{delimiter}\U0001f601{delimiter},"]
    found = read_all(reader, tmp_path, texts, delimiter)
    assert found[0][0] == found[0][2] == [["a", f'b{delimiter}"c', ""]]
    assert found[1][0] == found[1][2] == [["\u00e8", "\U0001f601", ","]]


@pytest.mark.parametrize("delimiter", ["", ",,", '"', "\n", "\r"])
def test_delimiters_that_cannot_be(reader: list[Path], tmp_path: Path, delimiter: str) -> None:
    message = "the delimiter has to be one character, and no double quote or new line"
    assert read_all(reader, tmp_path, ["a"], delimiter) == [[f"!0:0:{message}"] * 2 + [f"!csv:{message}"] * 2]


def test_texts_that_are_not_utf8(reader: list[Path], tmp_path: Path) -> None:
    ((rows, maps, lazy_rows, lazy_maps),) = read_all(reader, tmp_path, [b"a\nb\n\xff\n"])
    assert "UTF-8" in rows and "UTF-8" in maps
    assert lazy_rows.startswith("!invalid_data:") and lazy_maps == lazy_rows


def test_random_texts_give_the_rows_of_python(reader: list[Path], tmp_path: Path) -> None:
    """The texts have no lone `\\r`, which ends a line for Python, and those with a quote in the middle of a field are
    left out, because Python takes it as text."""
    chance = random.Random(66)
    texts = [
        "".join(chance.choices(["a", "é", ",", '"', '""', "\n", "\r\n", " "], k=chance.randrange(24)))
        for _ in range(2500)
    ]
    found = read_all(reader, tmp_path, texts)
    compared = 0
    for text, (rows, _, lazy_rows, _) in zip(texts, found, strict=True):
        if isinstance(rows, str):
            assert lazy_rows == "!csv:" + rows.split(":", 2)[2], repr(text)
        else:
            assert lazy_rows == [[field.replace("\r\n", "\n") for field in row] for row in rows], repr(text)
        if isinstance(rows, str) and rows.endswith(INSIDE):
            continue
        try:
            expected = [row for row in csv.reader(io.StringIO(text, newline=""), strict=True) if row]
        except csv.Error:
            assert isinstance(rows, str), repr(text)
        else:
            assert rows == expected, repr(text)
            compared += 1
    assert compared > 500
