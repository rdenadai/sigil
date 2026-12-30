"""Exercise the mandatory value limits in the installed compiler, outside the check budget."""

from pathlib import Path

from tests.comptime.test_evaluation import NESTED
from tests.frontend.native_check import build_errors


def test_comptime_counts_value_depth_and_each_shared_occurrence(native_check_binary: Path, tmp_path: Path) -> None:
    source = NESTED + """const FITS = comptime chain(64)
const TOO_DEEP = comptime chain(65)
const LARGE = comptime shared(18)
fn main() -> None:
    print(1)
"""
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    errors = build_errors(native_check_binary, tmp_path)
    first = NESTED.count("\n") + 1
    assert [(d["code"], d["line"], d["message"]) for d in errors] == [
        ("E0409", first + 1, "the value has more than 64 values inside each other"),
        ("E0409", first + 2, "the value is larger than 1 MiB"),
    ]


def test_comptime_counts_utf8_bytes_without_charging_a_root_pointer(native_check_binary: Path, tmp_path: Path) -> None:
    source = """fn double_text(n: int32) -> string:
    let s = 'é'
    for _ in 0..n:
        s := `{s}{s}`
    return s

const FITS = comptime double_text(19)
const LARGE = comptime double_text(20)
fn main() -> None:
    print(1)
"""
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    errors = build_errors(native_check_binary, tmp_path)
    assert [(d["code"], d["line"], d["message"]) for d in errors] == [
        ("E0409", 8, "the value is larger than 1 MiB"),
    ]


def test_comptime_counts_byte_elements_at_their_storage_width(native_check_binary: Path, tmp_path: Path) -> None:
    source = NESTED + """const FITS = comptime many(1048576)
const LARGE = comptime many(1048577)
fn main() -> None:
    print(1)
"""
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    errors = build_errors(native_check_binary, tmp_path)
    assert [(d["code"], d["line"], d["message"]) for d in errors] == [
        ("E0409", NESTED.count("\n") + 2, "the value is larger than 1 MiB"),
    ]


def test_comptime_memory_failure_does_not_abort_the_next_expression(native_check_binary: Path, tmp_path: Path) -> None:
    source = """fn double_text(n: int32) -> string:
    let s = 'x'
    for _ in 0..n:
        s := `{s}{s}`
    return s
const EXHAUSTED = comptime double_text(30)
const VALID = comptime double_text(4)
const TOO_BIG = comptime double_text(21)
fn main() -> None:
    print(VALID)
"""
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    errors = build_errors(native_check_binary, tmp_path)
    assert [(d["code"], d["line"], d["message"]) for d in errors] == [
        ("E0409", 6, "the evaluation needs more than 256 MiB of memory"),
        ("E0409", 8, "the value is larger than 1 MiB"),
    ]
