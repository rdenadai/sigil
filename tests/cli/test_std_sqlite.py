"""Types, records, reserved words, lowering, and linking of `std.data.sqlite`.

Coverage program: docs/examples/02-intermediate/30-sqlite.sl.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from src.cli.toolchain import sqlite_flags
from src.runtime_sources import SQLITE_SOURCES, RuntimeParts, runtime_link_options
from src.module_compiler import compile_module_graph
from src.module_graph import ENTRY_MODULE_KEY
from tests.cli.std_modules import analyze

IMPORTS = "import std.data.sqlite as sqlite\nimport std.chrono.time as time\nfrom std.data.sqlite import FromRow, SqliteError\n\n"
MAIN = "fn main() -> None:\n    print(1)\n"


def errors(tmp_path: Path, source: str) -> str:
    """Return the messages, notes and helps of a program that does not pass the analysis."""
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, source)
    return "\n".join(f"{error} {error.note} {error.help}" for error in caught.value.exceptions)  # type: ignore[attr-defined]


def using(*lines: str) -> str:
    body = "".join(f"    {line}\n" for line in lines)
    return f"{IMPORTS}@derive(FromRow)\nrecord User:\n    id: int64\n\nfn use(db: sqlite.Database) -> Result[None, Error]:\n{body}    return Ok(None)\n\n{MAIN}"


def record(*fields: str, head: str = "record Bad:") -> str:
    body = "".join(f"    {field}\n" for field in fields)
    return f"{IMPORTS}type Port = int32 where value > 0\n\n@derive(FromRow)\n{head}\n{body}\n{MAIN}"


def test_every_method_has_its_documented_type(tmp_path: Path) -> None:
    analyze(
        tmp_path,
        using(
            "let opened: Result[sqlite.Database, SqliteError] = sqlite.open('a', mode=sqlite.OpenMode.Read, timeout=time.seconds(1), wal=true)",
            "let changed: Result[int64, SqliteError] = db.execute('x', [1, 'a', None, true, 2.5])",
            "let rows: Result[list[sqlite.Row], SqliteError] = db.query('x', {'a': 1, 'b': None})",
            "let users: Result[list[User], SqliteError] = db.query_as[User]('x')",
            "let each: Result[Iterator[sqlite.Row], SqliteError] = db.rows('x')",
            "let id: int64 = db.last_id()",
            "let work: Result[sqlite.Transaction, SqliteError] = db.begin()",
            "let moved: Result[None, SqliteError] = db.migrate(['x'])",
            "let closed: Result[None, SqliteError] = db.close()",
            "let numbers: list[int32] = [1]",
            "try db.execute('x', numbers)",
            "let row: sqlite.Row = {'a': 1}",
            "try db.execute('x', row)",
            "try db.execute('x', [row.get('a')])",
        ),
    )


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("let _ = sqlite.open('a', mode='read')", "expects OpenMode"),
        ("let _ = db.query('x', ['a', User { id: 1 }])", "User"),
        ("let _ = db.query_as[int64]('x')", "int64"),
        ("let _ = db.query_as[Option[User]]('x')", "Option[User]"),
    ],
)
def test_wrong_calls(tmp_path: Path, line: str, message: str) -> None:
    assert message in errors(tmp_path, using(line))


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (record("names: list[string]"), "SQLite has no value for the type list[string]"),
        (record("deep: Option[Option[int64]]"), "SQLite has no value for the type Option[Option[int64]]"),
        (record("id = 7"), "Field 'Bad.id' needs a type"),
        (record("id: T", head="record Bad[T]:"), "A record with type parameters cannot derive FromRow"),
        (record("id: Unknown"), "Unknown"),
        (record("Red", head="enum Bad:"), "An enum cannot derive FromRow"),
        (f"@derive(FromRow)\nrecord Bad:\n    id: int64\n\n{MAIN}", "Import it: `from std.data.sqlite import FromRow`"),
    ],
)
def test_records_that_no_row_can_fill(tmp_path: Path, source: str, message: str) -> None:
    assert message in errors(tmp_path, source)


def test_a_class_says_which_part_of_its_method_is_wrong(tmp_path: Path) -> None:
    source = (
        f"{IMPORTS}class Own:\n    static fn from_row(row: sqlite.Row) -> int32:\n"
        "        return 1\n\nfn made[T: FromRow](row: sqlite.Row) -> Result[T, SqliteError]:\n    return T.from_row(row)\n\n"
        f"fn use(row: sqlite.Row) -> None:\n    print(made[Own](row))\n\n{MAIN}"
    )
    assert "'Own.from_row' is not `static fn from_row(row: Row) -> Result[Self, SqliteError]`" in errors(
        tmp_path, source
    )


def test_a_record_can_derive_both_forms(tmp_path: Path) -> None:
    source = (
        f"{IMPORTS}from std.formats.json import FromJson, ToJson\n\n@derive(FromRow, FromJson, ToJson)\n"
        f"record Both:\n    id: int64\n    port: Option[int32]\n\n{MAIN}"
    )
    analyze(tmp_path, source)


def test_the_calls_of_a_database_block_async_code(tmp_path: Path) -> None:
    source = f"{IMPORTS}async fn use(db: sqlite.Database) -> None:\n    print(db.query('x'))\n\n{MAIN}"
    assert "Blocking" in errors(tmp_path, source)


def test_only_a_program_with_the_module_links_sqlite(tmp_path: Path) -> None:
    def options(source: str) -> RuntimeParts:
        graph, analyses = analyze(tmp_path, source)
        return runtime_link_options(analyses, ENTRY_MODULE_KEY, compile_module_graph(graph, analyses))

    found = options("import std.data.sqlite as sqlite\n\nfn main() -> None:\n    let _ = sqlite.open(':memory:')\n")
    assert (found.sqlite, found.event_loop) == (True, True)
    assert not options("import std.files.fs as fs\n\nfn main() -> None:\n    print(fs.exists('x'))\n").sqlite


def test_a_build_without_sqlite_says_what_to_install(tmp_path: Path) -> None:
    source = Path("src/runtime") / SQLITE_SOURCES[0]
    built = subprocess.run(
        ["cc", "-D__has_include(x)=0", "-Wno-builtin-macro-redefined", "-fsyntax-only", str(source)],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert built.returncode != 0
    assert "std.data.sqlite needs the SQLite library, 3.37 or later: install libsqlite3-dev" in built.stderr


def test_the_flags_come_from_pkg_config_or_are_the_plain_library(monkeypatch: pytest.MonkeyPatch) -> None:
    def answer(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        assert command[2] == "sqlite3"
        return subprocess.CompletedProcess(command, 0, "-I/x" if command[1] == "--cflags" else "-L/y -lsqlite3", "")

    def fail(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr("src.cli.toolchain.which", lambda _: "/usr/bin/pkg-config")
    assert sqlite_flags("cc", answer)[1].args == ("-L/y", "-lsqlite3")
    assert sqlite_flags("cc", fail)[1].libs == ("sqlite3",)
