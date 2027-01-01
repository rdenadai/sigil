"""Exercise concrete type binding in native compile-time evaluation."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_comptime_specializes_generic_calls_in_each_scope(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "helpers.sl").write_text(
        """export fn collect[T](value: T) -> list[T]:
    let items: list[T] = [value]
    return items

export fn first[T](value: T) -> T:
    return collect[T](value).get(0)
""",
        encoding="utf-8",
    )
    (tmp_path / "main.sl").write_text(
        """import helpers
from helpers import collect

fn main() -> None:
    print(comptime helpers.first[int64](22))
    print(comptime helpers.first[string]('sigil'))
    print(comptime collect[string]('generic').get(0))
    print(comptime collect(18).get(0))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "22\nsigil\ngeneric\n18\n", "")


@pytest.mark.e2e
def test_native_comptime_dispatches_a_generic_static_method(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "helpers.sl").write_text(
        """export protocol Measure:
    static fn measure(value: int32) -> int32

export fn evaluate[T: Measure](value: int32) -> int32:
    return T.measure(value)
""",
        encoding="utf-8",
    )
    (tmp_path / "main.sl").write_text(
        """import helpers

class Double:
    pub static fn measure(value: int32) -> int32:
        return value * 2

class Identity[T]:
    pub static fn unchanged(value: T) -> T:
        return value

class Triple:
    pub static fn measure(value: int32) -> int32:
        return value * 3

fn main() -> None:
    print(comptime helpers.evaluate[Double](5))
    print(comptime helpers.evaluate[Triple](5))
    print(comptime Identity[int64].unchanged(123))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "10\n15\n123\n", "")


@pytest.mark.e2e
def test_native_comptime_calls_a_derived_json_decoder(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "codec.sl").write_text(
        """from std.formats.json import FromJson, Json, JsonError

export fn convert[T: FromJson](value: Json) -> Result[T, JsonError]:
    return T.from_json(value)
""",
        encoding="utf-8",
    )
    (tmp_path / "main.sl").write_text(
        """import codec
from std.formats.json import FromJson, Json

@derive(FromJson)
record Server:
    port: int32
    hosts: list[string]

fn check(value: Json) -> string:
    return match codec.convert[Server](value):
        Ok(server) => string(server.port)
        Err(error) => error.message

fn main() -> None:
    print(comptime check({'port': 80, 'hosts': []}))
    print(comptime check({'port': 81, 'hosts': ['a']}))
    print(comptime check({'port': 'bad', 'hosts': []}))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "80\n81\nport: expected an integer but got a text\n",
        "",
    )
