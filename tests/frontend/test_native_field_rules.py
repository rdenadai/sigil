"""What a record field cannot store, and what follows a rejected read or contract, as in the reference."""

import json
from pathlib import Path
import subprocess

import pytest

SHOW = "protocol Show:\n    fn show(self) -> string\n"


def diagnostics(binary: Path, tmp_path: Path, text: str) -> list[tuple[str, int, int, str]]:
    source = tmp_path / "main.sl"
    source.write_text(text, encoding="utf-8")
    check = subprocess.run([binary, "check", "--format=json", source], text=True, capture_output=True, check=False)
    return [
        (item["code"], item["line"], item["column"], item["message"]) for item in json.loads(check.stdout)["diagnostics"]
    ]


@pytest.mark.parametrize(
    ("declaration", "noun", "shown"),
    [
        ("record W:\n    item: Callable[int64]\n", "Record", "callable"),
        ("record W:\n    item: list[Callable[int64]]\n", "Record", "callable"),
        ("record W:\n    item: Callable[int64] & {}\n", "Record", "callable & {}"),
        (f"{SHOW}record W:\n    item: Show\n", "Record", "Show"),
        (f"{SHOW}record W:\n    item: Option[Show]\n", "Record", "Show"),
        ("enum E:\n    A { item: Callable[int64] }\n    B\n", "Variant", "callable"),
        ("record W[T]:\n    item: T\nrecord V:\n    item: W[Callable[int64]]\n", "Record", "callable"),
    ],
)
def test_a_field_cannot_store_a_function_or_a_protocol_value(
    native_codegen: Path, tmp_path: Path, declaration: str, noun: str, shown: str
) -> None:
    found = diagnostics(native_codegen, tmp_path, declaration)
    assert [(code, message) for code, _, _, message in found] == [("E0381", f"{noun} field cannot store '{shown}'")]


@pytest.mark.parametrize(
    ("read", "name"),
    [("x.hash.a", "hash"), ("r.a.hash.a", "hash"), ("x.hash.a.b", "hash"), ("r.hash.a", "hash"), ("xs.len.a", "len")],
)
def test_a_member_of_a_method_that_is_not_called_is_rejected(
    native_codegen: Path, tmp_path: Path, read: str, name: str
) -> None:
    text = f"record R:\n    a: int64\nfn main():\n    let r = R {{ a: 1 }}\n    let x = 5\n    let xs = [1]\n    print({read})\n"
    found = diagnostics(native_codegen, tmp_path, text)
    assert [(code, line, message) for code, line, _, message in found] == [
        ("E0371", 7, f"The method '{name}' is not called")
    ]


@pytest.mark.parametrize(
    "text",
    [
        "fn f() -> int64:\n    requires true\nlet z = (\nfn main():\n    print(1)\n",
        "fn main():\n    mut i = 0\n    loop i < 3:\n        invariant i >= 0\n    ) 3\n",
    ],
)
def test_the_line_after_a_contract_without_statements_is_skipped(
    native_codegen: Path, tmp_path: Path, text: str
) -> None:
    found = diagnostics(native_codegen, tmp_path, text)
    assert [code for code, _, _, _ in found if code != "E0388"] == ["E0400"]
    assert len(found) == ("loop" in text) + 1
