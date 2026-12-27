"""Check nominal refinements with the standalone compiler."""

import os
from pathlib import Path
import subprocess

import pytest

from tests.frontend.test_native_objects import build_and_run
from tests.frontend.test_native_sqlite import SQLITE_RUNTIME


@pytest.mark.e2e
def test_native_numeric_refinements_check_imported_bases_and_widen(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        """module base
export type Port = int32 where 1 <= value <= 65535
export type Negative = int32 where value < 0
"""
    )
    (tmp_path / "main.sl").write_text(
        """import base as network
from base import Port

type UserPort = Port where value >= 1024

fn wider(value: int64) -> int64:
    return value

fn suggested(value: int32) -> Result[UserPort, RefinementError]:
    return UserPort.from(value)

fn main():
    let preferred: UserPort = 8080
    print(wider(preferred))
    print(preferred)
    print(UserPort(preferred + 1))
    print(UserPort.parse('8082'))
    print(UserPort.parse('0'))
    print(UserPort.parse('invalid'))
    let options: list[Port] = [22, preferred]
    print(options)
    let registered: map[Port, string] = {22: 'ssh'}
    print(registered.get(22))
    match suggested(80):
        Ok(_) => print('unexpected port')
        Err(problem) => print(`{problem.type_name} {problem.message}`)
    match suggested(0):
        Ok(_) => print('unexpected zero')
        Err(problem) => print(`{problem.type_name} {problem.message}`)
    match network.Negative.from(-2):
        Ok(value) => print(wider(value))
        Err(problem) => print(problem.message)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "8080\n8080\n8081\nOk(8082)\nErr(Port requires 1 <= value <= 65535)\nErr(cannot parse 'invalid' as int32)\n"
        "[22, 8080]\nssh\nUserPort requires value >= 1024\nUserPort requires 1 <= value <= 65535\n-2\n",
        "",
    )


@pytest.mark.parametrize(
    ("function", "code", "message"),
    [
        (
            "fn bad():\n    let bad_port: Port = 0\n",
            "E0401",
            "0 is not a valid Port: requires value > 0",
        ),
        (
            "fn bad(raw: int32):\n    let bad_port: Port = raw\n",
            "E0300",
            "Cannot use int32 as Port without a check",
        ),
        (
            "fn bad():\n    let mixed: Union[Port, int32] = 1\n",
            "E0325",
            "Union[int32, Port] cannot tell Port from int32",
        ),
        (
            "fn bad(port: list[Port]) -> list[int32]:\n    return port\n",
            "E0300",
            "Cannot return list[Port]",
        ),
    ],
)
def test_native_numeric_refinements_reject_unchecked_values(
    native_codegen: Path, tmp_path: Path, function: str, code: str, message: str
) -> None:
    source = tmp_path / "main.sl"
    source.write_text("type Port = int32 where value > 0\n\n" + function)
    output = tmp_path / "program.o"
    result = subprocess.run(
        [native_codegen, "compile-object", source, output],
        text=True,
        capture_output=True,
        timeout=15,
        env={**os.environ, "PATH": ""},
    )
    assert result.returncode == 2, result.stderr
    assert f"{code}: {message}" in result.stdout
    assert not output.exists()


@pytest.mark.e2e
def test_native_from_row_checks_numeric_refinement_columns(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.data.sqlite as sqlite
from std.data.sqlite import FromRow

type Port = int32 where value > 0

@derive(FromRow)
record Server:
    port: Port
    previous: Option[Port]

fn main() -> Result[None, Error]:
    let db = try sqlite.open(':memory:')
    let good = try db.query_as[Server]('SELECT 8080 AS port, NULL AS previous')
    print(good.get(0))
    match db.query_as[Server]('SELECT 8080 AS port, 0 AS previous'):
        Ok(_) => print('unexpected port')
        Err(problem) => print(problem.message)
    try db.close()
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=SQLITE_RUNTIME)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "Server { port: 8080, previous: None }\nthe column 'previous' breaks a condition of Port: requires value > 0\n",
        "",
    )


@pytest.mark.e2e
def test_native_numeric_refinement_cast_checks_dynamic_values(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """type Port = int32 where value > 0

fn require_port(value: int32) -> Port:
    return Port(value)

fn main():
    print(require_port(0))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert result.returncode != 0
    assert result.stdout == ""
    assert "contract violated: Port requires value > 0" in result.stderr
    assert "blame: conversion" in result.stderr


def test_native_refinement_clause_cannot_change_the_value(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        "type Port = int32 where (value := 5) > 0\n\n"
        "fn main():\n"
        "    print(Port(0))\n"
    )
    output = tmp_path / "program.o"
    result = subprocess.run(
        [native_codegen, "compile-object", source, output],
        text=True,
        capture_output=True,
        timeout=15,
        env={**os.environ, "PATH": ""},
    )
    assert result.returncode == 2, result.stderr
    assert "E0392: The `where` clause of 'Port' must be pure but changes the variable 'value'" in result.stdout
    assert not output.exists()


@pytest.mark.e2e
def test_native_primitive_refinements_keep_typed_storage(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """type Label = string where 1 <= len(value) <= 4
type Known = bool where value
type Initial = char where value != c'?'

fn text(label: string) -> string:
    return label

fn main():
    let label: Label = 'ação'
    print(text(label))
    print(Label('x'))
    print(Label.parse('longer'))
    print(Known.parse('false'))
    print(Initial.parse('é'))
    print(Initial.parse('?'))
    let flags: list[Known] = [Known(true), true]
    print(flags)
    let labels: list[Label] = [label, 'a']
    print(labels)
    print(len(label))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "ação\nx\nErr(Label requires 1 <= len(value) <= 4)\nErr(Known requires value)\n"
        "Ok(U+00E9)\nErr(Initial requires value != c'?')\n[true, true]\n[ação, a]\n4\n",
        "",
    )


@pytest.mark.e2e
def test_native_string_refinement_uses_the_helpers_in_its_defining_module(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "tags.sl").write_text(
        """module tags

pure fn accepted(value: string) -> bool:
    return value.starts_with('tag:')

export type Tag = string where accepted(value)
"""
    )
    (tmp_path / "main.sl").write_text(
        """from tags import Tag

pure fn accepted(value: string) -> bool:
    return false

fn prefix(value: string) -> Tag:
    return Tag(`tag:{value}`)

fn main():
    let inferred: Tag = 'tag:static'
    print(inferred)
    print(prefix('é').slice(4, 5))
    print(Tag.from('tag:usual'))
    print(Tag.from('wrong'))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "tag:static\né\nOk(tag:usual)\nErr(RefinementError { type_name: Tag, message: requires accepted(value) })\n",
        "",
    )


@pytest.mark.e2e
def test_native_from_row_checks_refined_string_and_bool_columns(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.data.sqlite as sqlite
from std.data.sqlite import FromRow

type Name = string where len(value) > 0
type Enabled = bool where value

@derive(FromRow)
record Profile:
    name: Name
    enabled: Enabled

fn main() -> Result[None, Error]:
    let db = try sqlite.open(':memory:')
    let good = try db.query_as[Profile](`SELECT 'ação' AS name, 1 AS enabled`)
    print(good.get(0))
    match db.query_as[Profile](`SELECT '' AS name, 1 AS enabled`):
        Ok(_) => print('unexpected name')
        Err(problem) => print(problem.message)
    match db.query_as[Profile](`SELECT 'ação' AS name, 0 AS enabled`):
        Ok(_) => print('unexpected flag')
        Err(problem) => print(problem.message)
    try db.close()
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=SQLITE_RUNTIME)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "Profile { name: ação, enabled: true }\nthe column 'name' breaks a condition of Name: requires len(value) > 0\n"
        "the column 'enabled' breaks a condition of Enabled: requires value\n",
        "",
    )
