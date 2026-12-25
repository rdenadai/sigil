"""What `json.dump` writes, and `std.formats.json` in async functions, workers, and `comptime`.

Coverage program: docs/examples/02-intermediate/28b-json-documents.sl.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, require_libuv, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEADER = """import std.formats.json as json
from std.formats.json import Json, JsonError

fn show(value: Json, indent: int32 = 0) -> None:
    match json.dump(value, indent):
        Ok(text) => print(text)
        Err(error) => print(`{error.line} {error.column} {error.message}`)

"""


def test_layout(tmp_path: Path) -> None:
    value = {"a": [1, [], {}, [None, True]], "b": {"c": "d", "é": {}}, "": -0.5}
    source = f"""{HEADER}fn main() -> None:
    let value: Json = {{'a': [1, [], {{}}, [None, true]], 'b': {{'c': 'd', 'é': {{}}}}, '': -0.5}}
    for indent in [0, 1, 4]:
        show(value, indent)
    show(None, 2)
    show([], 2)
    show('x', 2)
"""
    expected = json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n"
    expected += "".join(json.dumps(value, ensure_ascii=False, indent=indent) + "\n" for indent in (1, 4))
    run_with_asan(tmp_path, source, f'{expected}null\n[]\n"x"\n')


def test_numbers(tmp_path: Path) -> None:
    source = f"""{HEADER}fn main() -> None:
    show(2.0)
    show(-0.0)
    show(float64(0.1))
    show(float64(1e22))
    show(float64('1.7976931348623157e308'))
    show(float64('5e-324'))
    show(-9223372036854775808)
    show(int8(7))
    show([1.5, float64('nan')])
    show({{'a': float64('inf')}})
    show(float64('-inf'))
"""
    expected = (
        "2.0\n-0.0\n0.1\n1e+22\n1.7976931348623157e+308\n5e-324\n-9223372036854775808\n7\n"
        "0 0 NaN has no JSON form\n0 0 infinity has no JSON form\n0 0 infinity has no JSON form\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_a_list_that_holds_itself_and_deep_values(tmp_path: Path) -> None:
    source = f"""{HEADER}fn nested(levels: int32) -> Json:
    let value: Json = 1
    for _ in 0..levels:
        value := [value]
    return value

fn main() -> None:
    show(nested(128))
    show(nested(129))
    let items: list[Json] = [1]
    items.append(items)
    show(items)
    items.clear()
"""
    message = "0 0 more than 128 values inside each other\n"
    run_with_asan(tmp_path, source, f"{'[' * 128}1{']' * 128}\n{message}{message}")


def test_a_negative_indent_breaks_the_contract(tmp_path: Path) -> None:
    source = f"{HEADER}fn main() -> None:\n    let wide = int32('-1')\n    show(1, wide)\n"
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0 and "contract violated: requires indent >= 0" in result.stderr


def test_errors_of_main(tmp_path: Path) -> None:
    source = (
        "import std.formats.json as json\n\nfn main() -> Result[None, Error]:\n"
        "    let _ = try json.parse('{')\n    return Ok(None)\n"
    )
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 1
    assert "line 1, column 2: expected a text or '}' but got the end of the text" in result.stderr


def test_deep_documents_in_tasks_and_workers(tmp_path: Path) -> None:
    require_libuv()
    deep = '{"a":' * 128 + "[]" + "}" * 128
    good = '{"a":' * 127 + "[1]" + "}" * 127
    source = f"""import std.files.io as io
import std.chrono.time as time
import std.concurrent.worker as worker
{HEADER}
async fn read(text: string) -> Result[int64, JsonError]:
    let fields = try json.parse(text)
    await time.sleep(time.milliseconds(1))
    return Ok((try json.dump(fields)).len())

fn measure(text: string) -> Result[int64, JsonError]:
    return Ok((try json.dump(try json.parse_value(text))).len())

async fn main() -> Result[None, Error]:
    let good = '{good}'
    let first = spawn(read(good))
    let second = spawn(read('{deep}'))
    print(await first)
    match await second:
        Ok(_) => print('read')
        Err(error) => print(error.column)
    print(try await worker.join(try worker.spawn(measure, good)))
    match try await worker.join(try worker.spawn(measure, '[1,')):
        Ok(_) => print('read')
        Err(error) => print(error.message)
    return Ok(None)
"""
    message = "line 1, column 4: expected a value but got the end of the text"
    run_with_asan(tmp_path, source, f"Ok({len(good)})\n641\nOk({len(good)})\n{message}\n")


def test_a_document_is_checked_when_the_program_is_built(tmp_path: Path) -> None:
    source = f"""{HEADER}pure fn port(text: string) -> int64:
    return match json.parse(text):
        Ok(fields) => whole(fields.get('port'))
        Err(error) => refuse(error.message)

pure fn whole(value: Json) -> int64:
    return match value:
        number: int64 => number
        _ => 0

pure fn refuse(message: string) -> int64:
    assert message == ''
    return 0

record Server:
    port: int64
    checked: bool

pure fn valid(text: string) -> bool:
    return match json.parse(text):
        Ok(_) => true
        Err(_) => false

pure fn server(text: string) -> Server:
    return Server {{ port: port(text), checked: valid(text) }}

fn main() -> None:
    print(comptime server('{{"port": 80}}'))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.returncode, result.stdout) == (0, "Server { port: 80, checked: true }\n"), result.stderr
    result = run_program(tmp_path, source.replace('"port": 80', '"port" 80'), capture_native_output=True)
    assert "E0408" in result.stderr
