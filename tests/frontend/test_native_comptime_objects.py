"""Exercise temporary class instances during native compile-time evaluation."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_comptime_runs_constructor_and_inherited_methods(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "base.sl").write_text(
        """export class Counter:
    current: int64

    fn new(current: int64):
        self.current = current

    pub fn add(value: int64 = 1) -> None:
        self.current += value

    pub fn total() -> int64:
        return self.current
""",
        encoding="utf-8",
    )
    (tmp_path / "counters.sl").write_text(
        """from base import Counter

const START_SCALE: int64 = 2

class DoubleCounter(Counter):
    fn new(current: int64):
        super(current * START_SCALE)

export fn measure(value: int64) -> int64:
    let counter = DoubleCounter(value)
    let sibling = counter
    sibling.add()
    sibling.add(value=3)
    return counter.total()
""",
        encoding="utf-8",
    )
    (tmp_path / "main.sl").write_text(
        """import counters

const VALUE = comptime counters.measure(4)

fn main() -> None:
    print(VALUE)
""",
        encoding="utf-8",
    )

    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "12\n", "")


@pytest.mark.e2e
def test_native_comptime_reads_nested_json_and_toml_documents(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        r"""import std.formats.json as json
import std.formats.toml as toml
from std.formats.json import FromJson

@derive(FromJson)
record Server:
    port: int64
    note: string

@derive(FromJson)
record Config:
    server: Server

fn json_port(text: string) -> int64:
    return match json.parse_as[Config](text):
        Ok(config) => config.server.port
        Err(error) => -1

fn toml_port(text: string) -> int64:
    return match toml.parse_as[Config](text):
        Ok(config) => config.server.port
        Err(error) => -1

fn json_error_line(text: string) -> int64:
    return match json.parse_value(text):
        Ok(_) => -1
        Err(error) => error.line

fn toml_error(text: string) -> string:
    return match toml.parse(text):
        Ok(_) => ''
        Err(error) => error.message

fn toml_note(text: string) -> string:
    return match toml.parse_as[Config](text):
        Ok(config) => config.server.note
        Err(error) => error.message

const JSON_PORT = comptime json_port('{"server":{"port":8080,"note":"json"}}')
const TOML_PORT = comptime toml_port('[server]\nport = 8080\nnote = "toml"\n')
const ERROR_LINE = comptime json_error_line('{"server":')
const TOML_NOTE = comptime toml_note('[server]\nport = 8080\nnote = "\\u03bb"\n')

fn main():
    print(JSON_PORT)
    print(TOML_PORT)
    print(ERROR_LINE)
    print(TOML_NOTE)
    print(comptime toml_error('port => 42'))
""",
        encoding="utf-8",
    )

    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "8080\n8080\n1\nλ\nline 1, column 7: expected a value but got '>'\n",
        "",
    )


@pytest.mark.e2e
def test_native_comptime_decodes_fieldless_document_enums(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "modes.sl").write_text(
        """export enum Mode:
    Debug
    Release
""",
        encoding="utf-8",
    )
    (tmp_path / "main.sl").write_text(
        r"""import std.formats.json as json
import std.formats.toml as toml
from modes import Mode
from std.formats.json import FromJson

@derive(FromJson)
record Settings:
    mode: Mode

fn json_mode(text: string) -> Option[Mode]:
    return match json.parse_as[Settings](text):
        Ok(settings) => settings.mode
        Err(_) => None

fn toml_mode(text: string) -> Option[Mode]:
    return match toml.parse_as[Settings](text):
        Ok(settings) => settings.mode
        Err(_) => None

fn json_error(text: string) -> string:
    return match json.parse_as[Settings](text):
        Ok(_) => ''
        Err(error) => error.message

fn toml_error(text: string) -> string:
    return match toml.parse_as[Settings](text):
        Ok(_) => ''
        Err(error) => error.message

const FROM_JSON = comptime json_mode('{"mode":"Debug"}')
const FROM_TOML = comptime toml_mode('mode = "Release"')
const ABSENT = comptime toml_mode('mode = "release"')

fn main() -> None:
    print(FROM_JSON)
    print(FROM_TOML)
    print(ABSENT)
    print(comptime json_error('{"mode":true}'))
    print(comptime toml_error('mode = "release"'))
""",
        encoding="utf-8",
    )

    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "Debug\n"
        "Release\n"
        "None\n"
        "mode: expected one of 'Debug', 'Release' but got true\n"
        "mode: expected one of 'Debug', 'Release' but got a text\n",
        "",
    )
