"""Exercise standard JSON codecs with the Sigil compiler and sanitizers."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_toml_infers_json_for_document_literals(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.formats.toml as toml

fn main() -> Result[None, Error]:
    print(try toml.dump({'limits': [1, 0.5], 'note': None, 'log': {'level': 'info'}}))
    return Ok(None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        'limits = [1, 0.5]\n\n[log]\nlevel = "info"\n\n',
        "",
    )


@pytest.mark.e2e
def test_native_purity_follows_imported_record_decoders(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.formats.toml as toml
from std.formats.json import FromJson

@derive(FromJson)
record Server:
    port: int32
    hosts: list[string] = []

pure fn port_of(text: string) -> int32:
    return match toml.parse_as[Server](text):
        Ok(server) => server.port
        Err(_) => 0

fn main() -> None:
    print(port_of('port = 80'))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "80\n", "")


@pytest.mark.e2e
def test_native_json_codecs_preserve_numbers_and_nested_options(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.formats.json as json
from std.formats.json import Json

fn main() -> Result[None, Error]:
    let original: Json = -9223372036854775808
    let text = try json.dump(original)
    print(text)
    print(try json.parse_as[int64](text))
    let nested = try json.parse_as[map[string, list[Option[int32]]]]('{"items": [1, null, 4]}')
    let values = nested.get('items') ?? []
    print(values.len())
    print(values.get(1) is None)
    print(values.get(2) ?? 0)
    match json.parse_as[int32]('3000000000'):
        Ok(_) => print(false)
        Err(_) => print(true)
    return Ok(None)
""",
        encoding="utf-8",
    )

    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "-9223372036854775808\n-9223372036854775808\n3\ntrue\n4\ntrue\n",
        "",
    )


@pytest.mark.e2e
def test_native_json_derives_decode_defaults_and_encode_records(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.formats.json as json
from std.formats.json import FromJson, ToJson

@derive(FromJson, ToJson)
record Coordinate:
    x: int32
    y: int32 = 9

@derive(FromJson, ToJson)
record Trace:
    origin: Coordinate
    route: list[Coordinate]

fn main() -> Result[None, Error]:
    let trace = try json.parse_as[Trace]('{"origin": {"x": 7}, "route": [{"x": 1, "y": 2}]}')
    print(trace.origin.y)
    let encoded = try json.dump(trace)
    let decoded = try json.parse_as[Trace](encoded)
    print(decoded == trace)
    match json.parse_as[Trace]('{"origin": {}, "route": []}'):
        Ok(_) => print(false)
        Err(_) => print(true)
    return Ok(None)
""",
        encoding="utf-8",
    )

    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "9\ntrue\ntrue\n", "")


@pytest.mark.e2e
def test_native_json_preserves_paths_for_refined_and_enum_fields(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.formats.json as json
from std.formats.json import FromJson, ToJson

type Port = int32 where 1 <= value <= 65535

enum Zone:
    Europe
    America

@derive(FromJson, ToJson)
record Address:
    port: Port = 443
    zone: Zone = Zone.Europe

fn main() -> Result[None, Error]:
    let address = try json.parse_as[Address]('{}')
    let encoded = try json.dump(address)
    print(encoded)
    print((try json.parse_as[Address](encoded)) == address)
    match json.parse_as[Address]('{"port": 65536}'):
        Ok(_) => print(false)
        Err(error) => print('port' in error.message)
    match json.parse_as[Address]('{"port": 80, "zone": "Outside"}'):
        Ok(_) => print(false)
        Err(error) => print('zone' in error.message)
    return Ok(None)
""",
        encoding="utf-8",
    )

    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        '{"port":443,"zone":"Europe"}\ntrue\ntrue\ntrue\n',
        "",
    )


@pytest.mark.e2e
def test_native_json_dispatches_custom_classes_inside_collections(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """import std.formats.json as json
from std.formats.json import Json, JsonError

class Color:
    pub name: string

    fn new(self, name: string):
        self.name = name

    pub static fn from_json(value: Json) -> Result[Color, JsonError]:
        return match value:
            name: string => Ok(Color(name))
            _ => Err(JsonError { message: 'expected color name' })

    pub fn to_json(self) -> Json:
        return self.name

fn main() -> Result[None, Error]:
    let colors = try json.parse_as[list[Color]]('["red", "blue"]')
    print(try json.dump(colors))
    return Ok(None)
""",
        encoding="utf-8",
    )

    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, '["red","blue"]\n', "")


@pytest.mark.e2e
def test_native_calls_primitive_json_decoders_directly(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """from std.formats.json import Json

fn main() -> Result[None, Error]:
    let greeting: Json = 'hello'
    print(try string.from_json(value=greeting))
    let reader = string.from_json
    print(try reader(greeting))
    let count: Json = 42
    print(try int32.from_json(count))
    match bool.from_json(greeting):
        Ok(_) => print(false)
        Err(_) => print(true)
    return Ok(None)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "hello\nhello\n42\ntrue\n", "")


@pytest.mark.e2e
def test_native_json_comparison_contextualizes_collection_literals(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """from std.formats.json import Json

fn main() -> None:
    let document: map[string, Json] = {'items': ['label', 1.5], 'nested': {'flags': [true, None]}}
    print(document.get('items') == ['label', 1.5])
    print((['label', 1.5]) == document.get('items'))
    print(document.get('nested') == {'flags': [true, None]})
    print(document.get('missing') == [])
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "true\ntrue\ntrue\nfalse\n", "")
