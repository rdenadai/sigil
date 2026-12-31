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
