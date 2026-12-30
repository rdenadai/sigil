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
    source.write_text("type Port = int32 where (value := 5) > 0\n\nfn main():\n    print(Port(0))\n")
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


@pytest.mark.parametrize(
    ("declarations", "expression", "wanted"),
    [
        (
            "type Label = string where 1 <= len(value) <= 4\n",
            "let bad: Label = 'longer'",
            "'longer' is not a valid Label",
        ),
        ("type Known = bool where value\n", "let bad: Known = false", "false is not a valid Known"),
        (
            "type Period = string where value in ['day', 'month']\n",
            "let bad: Period = 'year'",
            "'year' is not a valid Period",
        ),
        (
            "type Port = int32 where value in 10..20\n",
            "let bad: Port = 20",
            "20 is not a valid Port",
        ),
        ("type Initial = char where value != c'?'\n", "let bad: Initial = c'?'", "This value is not a valid Initial"),
        (
            "type Fraction = float64 where 0.0 < value <= 1.0\n",
            "let bad: Fraction = -1.25",
            "-1.25 is not a valid Fraction",
        ),
        (
            "type Even = int32 where even(value)\n\npure fn even(value: int32) -> bool:\n    return value % 2 == 0\n",
            "let bad: Even = 5",
            "5 is not a valid Even",
        ),
    ],
)
def test_native_refinement_constant_predicates_reject_invalid_literals(
    native_codegen: Path, tmp_path: Path, declarations: str, expression: str, wanted: str
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(f"{declarations}\nfn main():\n    {expression}\n")
    output = tmp_path / "program.o"
    result = subprocess.run(
        [native_codegen, "compile-object", source, output],
        text=True,
        capture_output=True,
        timeout=15,
        env={**os.environ, "PATH": ""},
    )
    assert result.returncode == 2, result.stderr
    assert f"E0401: {wanted}: requires" in result.stdout
    assert not output.exists()


@pytest.mark.e2e
def test_native_refinement_unknown_literals_are_checked_at_runtime(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """type Even = int32 where even(value)

pure fn even(value: int32) -> bool:
    # Exceed the condition evaluator's budget so this proof must wait for execution.
    let left = 100000
    loop left > 0:
        left -= 1
    let remainder = value % 2
    return remainder == 0

fn main():
    let good: Even = 6
    print(good)
    let bad: Even = 5
    print(bad)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert result.returncode != 0
    assert result.stdout == "6\n"
    assert "contract violated: Even requires even(value)" in result.stderr
    assert "blame: conversion" in result.stderr


@pytest.mark.e2e
def test_native_record_and_tuple_refinements_reuse_the_base_representation(
    native_codegen: Path, tmp_path: Path
) -> None:
    (tmp_path / "geometry.sl").write_text(
        """module geometry

export record Span[T]:
    label: string
    low: T
    high: T

export type Ordered = Span[int32] where value.low <= value.high
export type Nonempty = tuple[int32, string] where true
export type Empty = tuple[int32, string] where false
"""
    )
    (tmp_path / "main.sl").write_text(
        """from geometry import Span, Ordered, Nonempty, Empty

fn width(span: Ordered) -> int32:
    return span.high - span.low

fn show(span: Span[int32]) -> string:
    return span.label

fn main():
    let span = Ordered(Span { label: 'ação', low: 3, high: 10 })
    print(width(span))
    print(show(span))
    print(Ordered.from(Span { label: 'zero', low: 10, high: 3 }))
    print(span)
    let pair = Nonempty((2, 'yes'))
    let (number, text) = pair
    print(`{number}: {text}`)
    print(Empty.from((0, '')))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "7\nação\nErr(RefinementError { type_name: Ordered, message: requires value.low <= value.high })\n"
        "Span { label: ação, low: 3, high: 10 }\n2: yes\n"
        "Err(RefinementError { type_name: Empty, message: requires false })\n",
        "",
    )


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("type Invalid = tuple[int32, list[int32]] where true", "E0400: A refinement cannot have the base"),
        (
            "type Checked = tuple[int32, string] where true\n\nfn main():\n    let coerced: Checked = (1, 'unverified')",
            "E0300: Cannot use tuple[int32, string] as Checked without a check",
        ),
        (
            "type Checked = tuple[int32, string] where true\n\nfn main():\n    print(Checked.parse('1'))",
            "E0362: The type 'Checked' has no member 'parse'",
        ),
    ],
)
def test_native_refinement_aggregates_keep_checked_entries(
    native_codegen: Path, tmp_path: Path, text: str, message: str
) -> None:
    source = tmp_path / "main.sl"
    source.write_text(text + "\n")
    output = tmp_path / "program.o"
    result = subprocess.run(
        [native_codegen, "compile-object", source, output],
        text=True,
        capture_output=True,
        timeout=15,
        env={**os.environ, "PATH": ""},
    )
    assert result.returncode == 2, result.stderr
    assert message in result.stdout
    assert not output.exists()


@pytest.mark.e2e
def test_native_refinements_embed_real_and_comptime_literals(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """type Fraction = float64 where value > 0.0 and value <= 1.0
type Negative = float32 where value < 0.0
type Port = int32 where value > 0
type Name = string where len(value) > 0

fn main():
    let fraction: Fraction = 0.5
    let full: Fraction = 1
    let negative: Negative = -1.25
    let port: Port = comptime (30 + 10)
    let name: Name = comptime 'ok'
    print(fraction)
    print(full)
    print(negative)
    print(port)
    print(name)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "0.5\n1\n-1.25\n40\nok\n", "")


@pytest.mark.parametrize("condition", ["value > BASE", "bounded(value)"])
def test_native_refinement_proves_literals_in_its_defining_scope(
    native_codegen: Path, tmp_path: Path, condition: str
) -> None:
    (tmp_path / "bands.sl").write_text(
        f"""module bands

const BASE: int32 = 10

pure fn bounded(value: int32) -> bool:
    return value > BASE

export type Upper = int32 where {condition}
"""
    )
    source = tmp_path / "main.sl"
    source.write_text(
        """from bands import Upper

const BASE: int32 = 1

pure fn bounded(value: int32) -> bool:
    return true

fn main():
    let wrong: Upper = 5
    print(wrong)
"""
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
    assert f"E0401: 5 is not a valid Upper: requires {condition}" in result.stdout
    assert not output.exists()


@pytest.mark.e2e
def test_native_refined_elements_widen_only_in_fresh_untyped_collections(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """type Port = int32 where value > 0

fn main():
    let port: Port = 22
    let ports = [port]
    ports.append(0)
    print(ports)

    let registered = {port: port}
    registered.set(0, 0)
    print(registered.get(0))

    let indices = {port}
    indices.add(0)
    print(indices.contains(0))

    let (pair_port, text) = (port, 'port')
    pair_port := 0
    print(`{text} {pair_port}`)

    let checked: list[Port] = [port]
    let copied: list[int32] = [...checked]
    copied.append(0)
    print(checked)
    print(copied)
    let checked_copy: list[Port] = [...checked]
    print(checked_copy)

    let optional: Option[Port] = None
    let unheld = optional ?? 0
    let held: Port = optional ?? 23
    print(unheld)
    print(held)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "[22, 0]\n0\ntrue\nport 0\n[22]\n[22, 0]\n[22]\n0\n23\n",
        "",
    )


@pytest.mark.e2e
def test_native_refinement_membership_and_iteration_use_the_base_value(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """type Port = int32 where value > 0
type Label = string where len(value) > 0

fn main():
    let ports: list[Port] = [3]
    print(0 in ports)
    print(3 in ports)

    let label: Label = 'ação'
    print('ç' in label)
    let count: int32 = 0
    for item in label:
        count += 1
    print(count)
    let exact: Label = '42'
    print(int32(exact))
    print(int64(Port(5)))
    let total = 0
    for item in Port(2)..=Port(4):
        total += item
    for item in range(Port(2), Port(5)):
        total += item
    print(total)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "false\ntrue\ntrue\n4\n42\n5\n18\n", "")


@pytest.mark.e2e
def test_refinement_predicates_read_constants_and_shadow_value(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """const NAMES = ['a']
type Name = string where value in NAMES

pure fn some(test: Callable[int64, bool] & {}) -> bool:
    return test(4)

type Bound = int64 where some(lambda value => value == 4)

fn main() -> None:
    let label: Name = 'a'
    let n: Bound = 3
    print(label)
    print(n)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "a\n3\n", "")


@pytest.mark.e2e
def test_comptime_refines_nested_elements_without_retyping_the_source(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """type Port = int32 where 1 <= value <= 65535
fn ports() -> list[int32]:
    return [80, 443]
const VALUE: list[Port] = comptime ports()
const OTHER = comptime ports()
fn main():
    print(VALUE)
    print(OTHER)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "[80, 443]\n[80, 443]\n", "")


def test_comptime_rejects_invalid_refined_element(native_check_binary: Path, tmp_path: Path) -> None:
    from tests.frontend.native_check import build_errors

    (tmp_path / "main.sl").write_text(
        """type Port = int32 where 1 <= value <= 65535
fn ports() -> list[int32]:
    return [80, 0]
const VALUE: list[Port] = comptime ports()
fn main():
    print(VALUE)
"""
    )
    [error] = build_errors(native_check_binary, tmp_path)
    assert error["code"] == "E0401"
    assert "0 is not a valid Port" in str(error["message"])


@pytest.mark.e2e
def test_byte_literal_satisfies_refinement(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """type Letter = byte where value == b'a'
fn main():
    let letter: Letter = b'a'
    print(letter == b'a')
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "true\n", "")


@pytest.mark.e2e
def test_comptime_keeps_generic_fields_and_variadic_elements(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """type Port = int32 where 1 <= value <= 65535
record Box[T]:
    item: T
enum Tree[T]:
    Leaf
    Node { value: T, next: Tree[T] }
fn tree() -> Tree[int32]:
    return Tree.Node { value: 443, next: Tree.Leaf }
const B: Box[Port] = comptime Box { item: 80 }
const E: Tree[Port] = comptime tree()
const V: tuple[Port, ...] = comptime (80, 443)
fn main():
    print(B.item)
    match E:
        Tree.Node { value } => print(value)
        Tree.Leaf => print(0)
    print(V)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "80\n443\n(80, 443)\n", "")


@pytest.mark.e2e
@pytest.mark.parametrize("last", [5, 3])
def test_comptime_falls_back_to_runtime_for_unproven_elements(native_codegen: Path, tmp_path: Path, last: int) -> None:
    (tmp_path / "main.sl").write_text(
        f"""type Broken = int32 where 10 // (value - 3) >= 0
fn go() -> list[Broken]:
    return comptime [4, {last}]
fn main():
    print(go())
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    if last == 5:
        assert (result.returncode, result.stdout, result.stderr) == (0, "[4, 5]\n", "")
    else:
        assert result.returncode != 0
        assert "division by zero" in result.stderr.lower()


@pytest.mark.parametrize(("kind", "prefix"), [("char", "c"), ("byte", "b")])
def test_native_scalar_refinement_diagnostic(native_check_binary: Path, tmp_path: Path, kind: str, prefix: str) -> None:
    from tests.frontend.native_check import build_errors

    (tmp_path / "main.sl").write_text(
        f"""type Initial = {kind} where value != {prefix}'?'
fn main():
    let bad: Initial = {prefix}'?'
    print(bad)
"""
    )
    (error,) = build_errors(native_check_binary, tmp_path)
    assert (error["code"], error["line"], error["column"]) == ("E0401", 3, 24)
    assert error["message"] == f"This value is not a valid Initial: requires value != {prefix}'?'"


@pytest.mark.parametrize(
    ("declaration", "column"),
    [
        ("record Box:\n    size: Even = 81", 18),
        ("enum Choice:\n    Box { size: Even = 81 }\n    Empty", 24),
    ],
)
def test_native_refined_field_defaults(
    native_check_binary: Path, tmp_path: Path, declaration: str, column: int
) -> None:
    from tests.frontend.native_check import build_errors

    (tmp_path / "main.sl").write_text(
        f"""type Even = int32 where even(value)
pure fn even(n: int32) -> bool:
    return n % 2 == 0

{declaration}

fn main():
    print(1)
"""
    )
    (error,) = build_errors(native_check_binary, tmp_path)
    assert (error["code"], error["line"], error["column"]) == ("E0401", 6, column)
    assert error["message"] == "81 is not a valid Even: requires even(value)"


@pytest.mark.e2e
def test_native_comptime_widens_the_parts_of_a_refined_value(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """type Port = int32 where 1 <= value <= 65535
type Ratio = float64 where 0.0 <= value <= 1.0
const ports: map[int64, Port] = comptime {5: 80}
const ratios: list[Ratio] = comptime [0.5, 0.25]

fn main():
    print(ports.len())
    print(ratios.get(1))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "1\n0.25\n", "")
