"""A member that a value does not have is an error with a position, not a missing feature."""

import json
from pathlib import Path
import subprocess

import pytest

PRELUDE = """record R:
    a: int64
enum E:
    A
    B
type Name = string where value.len() > 0
"""
MATCH = "Use `match` to read the fields of a variant"
FIELDS = "Use one of the record's declared fields"


def no_members(kind: str, help: str = "") -> tuple[str, int, str, str]:
    return ("E0362", 11, f"Type '{kind}' has no members", help)


def unknown(kind: str, member: str) -> tuple[str, int, str, str]:
    return ("E0362", 13, f"Unknown {kind} member '{member}'", "")


CASES = [
    ("Result[int64, string]", "Ok(1)", ".unwrap()", no_members("Result[int64, string]")),
    ("Result[int64, string]", "Ok(1)", ".zork", no_members("Result[int64, string]")),
    ("Option[int64]", "None", ".unwrap()", no_members("Option[int64]")),
    ("Union[int64, string]", "1", ".unwrap()", no_members("Union[int64, string]")),
    ("E", "E.A", ".zork()", no_members("E", MATCH)),
    ("tuple[int64, int64]", "(1, 2)", ".zork", no_members("tuple[int64, int64]")),
    ("int64", "1", ".zork()", no_members("int64")),
    ("bool", "true", ".zork", no_members("bool")),
    ("byte", "b'a'", ".zork()", no_members("byte")),
    ("float64", "1.0", ".zork", unknown("float64", "zork")),
    ("char", "c'a'", ".zork()", unknown("char", "zork")),
    ("Name", "Name('a')", ".unwrap()", unknown("string", "unwrap")),
    ("list[int64]", "[1]", ".zork", unknown("collection", "zork")),
    ("set[int64]", "{1}", ".zork", unknown("collection", "zork")),
    ("map[string, int64]", "{'a': 1}", ".zork", unknown("map", "zork")),
    ("array[int32, 2]", "![1, 2]", ".zork()", unknown("array", "zork")),
    ("R", "R { a: 1 }", ".zork()", ("E0308", 13, "Unknown member 'zork' on 'R'", FIELDS)),
]


@pytest.mark.parametrize(("kind", "value", "member", "expected"), CASES)
def test_an_unknown_member_is_reported_as_the_reference_does(
    native_codegen: Path, tmp_path: Path, kind: str, value: str, member: str, expected: tuple[str, int, str, str]
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        f"{PRELUDE}fn f() -> {kind}:\n    return {value}\nfn main() -> None:\n    let x = f()\n    print(x{member})\n",
        encoding="utf-8",
    )
    check = subprocess.run(
        [native_codegen, "check", "--format=json", source], text=True, capture_output=True, check=False
    )
    found = [
        (item["code"], item["column"], item["message"], item.get("help") or "")
        for item in json.loads(check.stdout)["diagnostics"]
    ]
    assert found == [expected]
