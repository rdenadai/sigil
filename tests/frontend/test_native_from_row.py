"""Check generated SQLite record readers and their static protocol dispatch."""

import os
from pathlib import Path
import subprocess

import pytest

from tests.frontend.test_native_objects import build_and_run
from tests.frontend.test_native_sqlite import SQLITE_RUNTIME


@pytest.mark.e2e
def test_native_from_row_derives_imported_records_and_applies_defaults(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "model.sl").write_text(
        """module model
from std.data.sqlite import FromRow as SqliteRecord

export enum State:
    Ready
    Waiting

@derive(SqliteRecord)
export record Entry:
    number: int32
    label: Option[string] = 'default'
    state: State
    flag: bool
    data: list[byte]
"""
    )
    (tmp_path / "main.sl").write_text(
        """import std.data.sqlite as sqlite
import model as app
from model import Entry

fn main() -> Result[None, Error]:
    let db = try sqlite.open(':memory:')
    let command = `SELECT 4 AS number, 'Ready' AS state, 1 AS flag, x'80' AS data`
    let earlier = try db.query_as[Entry](command)
    print(earlier.get(0))
    let row = (try db.query(`{command}, NULL AS label`)).get(0)
    print(try Entry.from_row(row))
    print((try app.Entry.from_row(row)).state)
    let bad = db.query_as[Entry](command.replace(`'Ready'`, `'Unknown'`))
    match bad:
        Ok(_) => print('unexpected enum')
        Err(error) => print(error.message)
    try db.close()
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=SQLITE_RUNTIME)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "Entry { number: 4, label: default, state: Ready, flag: true, data: [128] }\n"
        "Entry { number: 4, label: None, state: Ready, flag: true, data: [128] }\nReady\n"
        "the column 'state' has a TEXT, which is not one of 'Ready', 'Waiting'\n",
        "",
    )


@pytest.mark.parametrize(
    ("declaration", "message"),
    [
        ("record Entry[T]:\n    item: T\n", "A record with type parameters cannot derive FromRow"),
        ("record Entry:\n    item: complex\n", "'Entry' cannot derive FromRow: the field 'item' does not have it"),
        ("record Entry:\n    item = 1\n", "Field 'Entry.item' needs a type, which decides what its column can have"),
    ],
)
def test_native_from_row_rejects_invalid_record_shapes(
    native_codegen: Path, tmp_path: Path, declaration: str, message: str
) -> None:
    entry = tmp_path / "main.sl"
    entry.write_text("from std.data.sqlite import FromRow\n@derive(FromRow)\n" + declaration)
    output = tmp_path / "program.o"
    result = subprocess.run(
        [native_codegen, "compile-object", entry, output],
        text=True,
        capture_output=True,
        timeout=15,
        env={**os.environ, "PATH": ""},
    )
    assert result.returncode == 2, result.stderr
    assert f"E0410: {message}" in result.stdout
    assert not output.exists()
