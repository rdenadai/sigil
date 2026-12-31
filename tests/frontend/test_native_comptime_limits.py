"""Exercise the mandatory value limits in the installed compiler, outside the check budget."""

from pathlib import Path

from tests.comptime.test_evaluation import NESTED
from tests.frontend.native_check import build_errors
from tests.frontend.native_linker import invoke


def test_comptime_counts_value_depth_and_each_shared_occurrence(native_check_binary: Path, tmp_path: Path) -> None:
    source = (
        NESTED
        + """const FITS = comptime chain(64)
const TOO_DEEP = comptime chain(65)
const LARGE = comptime shared(18)
fn main() -> None:
    print(1)
"""
    )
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
    source = (
        NESTED
        + """const FITS = comptime many(1048576)
const LARGE = comptime many(1048577)
fn main() -> None:
    print(1)
"""
    )
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    errors = build_errors(native_check_binary, tmp_path)
    assert [(d["code"], d["line"], d["message"]) for d in errors] == [
        ("E0409", NESTED.count("\n") + 2, "the value is larger than 1 MiB"),
    ]


def test_comptime_memory_failure_does_not_abort_the_next_expression(native_check_binary: Path, tmp_path: Path) -> None:
    source = """fn hold() -> int64:
    let items: list[string] = []
    let block = 'x'.repeat(524288)
    for i in 0..1024:
        items.append(`{block}{i}`)
    return len(items)
const EXHAUSTED = comptime hold()
const VALID = comptime 8 + 1
const TOO_BIG = comptime 'x'.repeat(1048577)
fn main() -> None:
    print(VALID)
"""
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    errors = build_errors(native_check_binary, tmp_path)
    assert [(d["code"], d["line"], d["message"]) for d in errors] == [
        ("E0409", 7, "the evaluation needs more than 256 MiB of memory"),
        ("E0409", 9, "the value is larger than 1 MiB"),
    ]


def test_comptime_full_mebibyte_reaches_the_executable(
    standalone_linker: tuple[Path, dict[str, str]], tmp_path: Path
) -> None:
    source = tmp_path / "src" / "main.sl"
    source.parent.mkdir(exist_ok=True)
    source.write_text(
        NESTED
        + """const VALUE = comptime many(1048576)
fn main() -> None:
    print(len(VALUE))
    print(VALUE.get(0))
    print(VALUE.get(1048575))
""",
        encoding="utf-8",
    )
    result = invoke(standalone_linker, source, "run", str(source))
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1048576\n1\n1\n"


def test_comptime_stack_failure_is_reported_by_the_parent(native_check_binary: Path, tmp_path: Path) -> None:
    source = """fn deep(x: int64) -> int64:
    return deep(x + 1) + 1
const VALUE = comptime deep(1)
fn main() -> None:
    print(1)
"""
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    errors = build_errors(native_check_binary, tmp_path)
    assert [(d["code"], d["line"], d["message"]) for d in errors] == [
        ("E0409", 3, "the calls are too deep for the 8 MiB of stack that an evaluation has"),
    ]
