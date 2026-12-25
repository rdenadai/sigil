"""The messages of `std.toml`, what `toml.dump` writes, and records from TOML.

Coverage program: docs/examples/02-intermediate/28d-toml-documents.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, require_libuv, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEADER = """import std.toml as toml
from std.json import FromJson, Json, JsonError, ToJson

fn show[T: ToJson](value: T) -> None:
    match toml.dump(value):
        Ok(text) => print(text)
        Err(error) => print(`{error.message} | {error.path} {error.line} {error.column}`)

"""


def literal(text: str) -> str:
    escapes = {"\\": "\\\\", "'": "\\'", "\n": "\\n", "\r": "\\r", "\x01": "\\u{1}"}
    return "'" + "".join(escapes.get(letter, letter) for letter in text) + "'"


def test_an_error_has_its_place_and_leaks_nothing(tmp_path: Path) -> None:
    twice = "is there twice"
    cases = [
        ("a = 1 b", 1, 7, "expected the end of the line but got 'b'"),
        ("a", 1, 2, "expected '=' but got the end of the text"),
        ("= 1", 1, 1, "expected a key but got '='"),
        ("é = 1", 1, 1, "expected a key but got 'é'"),
        ("\ufeffa = 1", 1, 1, "expected a key but got a byte order mark"),
        ("a =\nb = 1", 1, 4, "expected a value but got the end of the line"),
        ("a = 'é' é", 1, 9, "expected the end of the line but got 'é'"),
        ("a = 1\r\n\r\na = 2", 3, 1, 'the key "a" has a value already'),
        ("a.b.c = 1\na.b = 2", 2, 1, 'the key "b" has a value already'),
        ("a = {b = 1}\na.c = 2", 2, 1, 'the key "a" has a value already'),
        ("[a]\n[ a ]", 2, 3, f'the table "a" {twice}'),
        ("[a.b]\n[a]\nx = [1]\n[a]", 4, 2, f'the table "a" {twice}'),
        ("a.b = 1\n[a]", 2, 2, f'the table "a" {twice}'),
        ("[a.b]\n[a]\nb.c = 1", 3, 1, 'the table "b" has a header, so a key cannot add to it'),
        ("[[a]]\n[a]", 2, 2, f'the table "a" {twice}'),
        ("[a]\n[[a]]", 2, 3, '"a" is a table already, and no list of tables'),
        ("a = []\n[[a]]", 2, 3, 'the key "a" has a value already'),
        ("[a", 1, 3, "expected ']' but got the end of the text"),
        ("[[a]", 1, 5, "expected ']]' but got the end of the text"),
        ("a = [1, 'x', {b = [2", 1, 21, "expected ',' or ']' but got the end of the text"),
        ("a = [1,\n  2 3]", 2, 5, "expected ',' or ']' but got a number"),
        ("a = {b = 1", 1, 11, "expected ',' or '}' but got the end of the text"),
        ("a = {b = 1,}", 1, 12, "expected a key but got '}'"),
        ("a = 9223372036854775808", 1, 5, "an int64 cannot hold this number"),
        ("a = -0x1", 1, 7, "expected the end of the line but got 'x'"),
        ("a = 0x8000000000000000", 1, 5, "an int64 cannot hold this number"),
        ("a = 0o18", 1, 8, "a number in base 8 cannot have this digit"),
        ("a = 1e999", 1, 5, "a float64 cannot hold this number"),
        ("a = 1__0", 1, 7, "expected a digit but got '_'"),
        ("a = 01", 1, 5, "a number cannot start with 0 and another digit"),
        ("a = null", 1, 5, "expected a value but got 'null'"),
        ("a = 1900-02-29", 1, 13, "29 is not a day of this month"),
        ("a = 25:00:00", 1, 5, "25 is not an hour"),
        ("a = 2023-01-01T10:00", 1, 21, "expected ':' but got the end of the text"),
        ('b = ["x"]\na = "x', 2, 5, "a text that does not end"),
        ('a = "x\ny"', 1, 7, "a text cannot have the end of the line"),
        ('a = "\\x"', 1, 6, "a text cannot have a backslash before 'x'"),
        ('a = "\\uD800"', 1, 6, "an escape for no character"),
        ('a = "\\U0011000"', 1, 15, "expected 8 hexadecimal digits after \\U but got a double quote"),
        ("a = 1 # \x01", 1, 9, "a comment cannot have U+0001"),
        ("a = " + "[" * 128, 1, 132, "more than 128 values inside each other"),
        (".".join("a" * 129) + " = 1", 1, 1, "more than 128 values inside each other"),
        ("[" + ".".join("a" * 128) + "]", 1, 2, "more than 128 values inside each other"),
    ]
    lines = "".join(f"    read({literal(text)})\n" for text, *_ in cases)
    source = f"""{HEADER}fn read(text: string) -> None:
    match toml.parse(text):
        Ok(fields) => print(fields)
        Err(error) => print(`{{error.line}} {{error.column}} {{error.message}}`)

fn main() -> None:
{lines}"""
    expected = "".join(f"{line} {column} line {line}, column {column}: {text}\n" for _, line, column, text in cases)
    run_with_asan(tmp_path, source, expected)


def test_layout(tmp_path: Path) -> None:
    source = f"""{HEADER}fn nested(levels: int32) -> Json:
    let value: Json = 1
    for _ in 0..levels:
        value := [value]
    return value

fn main() -> None:
    show({{
        'none': None, 'x.y': {{'a': None}}, 'empty': [], 'm': {{}}, 'users': [{{}}, {{'p': None, 'q': 'é\\u{{7f}}"'}}],
        'mixed': [1, {{'a': None, 'b c': {{'d': 1}}}}, {{}}], 'deep': {{'in': {{'': 2.0}}}}
    }})
    show({{'i': float64('inf'), 'j': -float64('inf'), 'n': float64('nan')}})
    show({{'a': {{'b': [1, None]}}}})
    show({{'a': [{{'b': 1}}, {{'b': {{'c': [None]}}}}]}})
    show({{'a': [1, {{'b': [None]}}]}})
    show([1])
    show('x')
    show({{'a': nested(128)}})
    let items: list[Json] = [1]
    items.append(items)
    show({{'a': items}})
    items.clear()
"""
    expected = """empty = []
mixed = [1, { "b c" = { d = 1 } }, {}]

["x.y"]

[m]

[[users]]

[[users]]
q = "é\\u007F\\""

[deep.in]
"" = 2.0

i = inf
j = -inf
n = nan

a.b[1]: a list in TOML cannot have a None | a.b[1] 0 0
a[1].b.c[0]: a list in TOML cannot have a None | a[1].b.c[0] 0 0
a[1].b[0]: a list in TOML cannot have a None | a[1].b[0] 0 0
"""
    no_table = "a TOML document is a table, so only a map or a record can become one |  0 0\n"
    deep = "more than 128 values inside each other |  0 0\n"
    run_with_asan(tmp_path, source, expected + no_table * 2 + deep * 2)


def test_records(tmp_path: Path) -> None:
    source = f"""{HEADER}@derive(FromJson, ToJson)
record Address:
    host: string
    port: Option[int32]

class Color:
    pub name: string

    fn new(self, name: string):
        self.name = name

    pub static fn from_json(value: Json) -> Result[Color, JsonError]:
        return match value:
            name: string => Ok(Color(name))
            _ => Err(JsonError {{ message: 'a color is a text' }})

    pub fn to_json(self) -> Json:
        return self.name

@derive(FromJson, ToJson)
record Config:
    title: string
    site: Address
    mirrors: list[Address] = []
    named: map[string, Address] = {{}}
    ports: list[int32] = [80]

fn again[T: FromJson & ToJson](text: string) -> None:
    match toml.parse_as[T](text):
        Ok(found) => show(found)
        Err(error) => print(`{{error.message}} | {{error.path}} {{error.line}} {{error.column}}`)

fn main() -> None:
    let start = 'title = "x"\\nsite.host = "a"\\n'
    again[Config](`{{start}}[[mirrors]]\\nhost = "b"\\nport = 3\\n[named.q]\\nhost = "c"\\nnew = 1`)
    again[Config](`{{start}}[[mirrors]]\\nhost = "b"\\n[[mirrors]]\\nport = 3`)
    again[Config](`{{start}}site.port = 3000000000`)
    again[Config](`{{start}}ports = [1, "2"]`)
    again[Config]('title = "x"\\nsite = 3')
    again[Config]('title =')
    again[map[string, Color]]('a = "red"')
    again[map[string, Color]]('a = "red"\\nb = 1')
"""
    expected = """title = "x"
ports = [80]

[site]
host = "a"

[[mirrors]]
host = "b"
port = 3

[named.q]
host = "c"

mirrors[1].host: the field is missing | mirrors[1].host 0 0
site.port: an int32 cannot hold 3000000000 | site.port 0 0
ports[1]: expected an integer but got a text | ports[1] 0 0
site: expected an object but got 3 | site 0 0
line 1, column 8: expected a value but got the end of the text |  1 8
a = "red"

b: a color is a text | b 0 0
"""
    run_with_asan(tmp_path, source, expected)


def test_comptime_tasks_and_workers(tmp_path: Path) -> None:
    require_libuv()
    source = f"""import std.io as io
import std.worker as worker
{HEADER}pure fn port(text: string) -> int64:
    return match toml.parse(text):
        Ok(fields) => whole(fields.get('port'))
        Err(error) => -error.column

pure fn whole(value: Json) -> int64:
    return match value:
        number: int64 => number
        _ => 0

pure fn written(size: int64) -> string:
    return match toml.dump({{'size': size}}):
        Ok(text) => text
        Err(error) => error.message

fn measure(text: string) -> Result[int64, toml.TomlError]:
    return Ok((try toml.dump(try toml.parse(text))).len())

async fn read(text: string) -> Result[int64, toml.TomlError]:
    let fields = try toml.parse(text)
    let _ = await io.sleep(1)
    return Ok((try toml.dump(fields)).len())

async fn main() -> Result[None, Error]:
    print(comptime port('port = 80'))
    print(comptime port('port 80'))
    print(comptime written(3))
    print(await spawn(read('a = 1')))
    print(try await worker.join(try worker.spawn(measure, 'a = 1')))
    match try await worker.join(try worker.spawn(measure, 'a = [1,')):
        Ok(_) => print('read')
        Err(error) => print(error.message)
    return Ok(None)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.returncode, result.stdout) == (
        0,
        "80\n-6\nsize = 3\n\nOk(6)\nOk(6)\nline 1, column 8: expected a value but got the end of the text\n",
    ), result.stderr
