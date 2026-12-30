# The steps of an HTTP JSON answer (#710), without a network. Arguments: operation, payload, count.

import std.system.env as env
import std.formats.encoding as encoding
import std.formats.json as json
import std.network.http as http
from std.formats.json import FromJson, Json, ToJson

@derive(FromJson, ToJson)
record User:
    id: int64
    name: string
    admin: bool

fn users(count: int64) -> list[User]:
    let found: list[User] = []
    for i in 0..count:
        found.append(User { id: i, name: `Ana "{i}" é\n`, admin: i % 2 == 0 })
    return found

# A prototype of a JSON writer that goes straight to bytes, to compare with `dump` and `encode`. It is compact, and
# it has no depth limit and no float64, which the payloads do not need.
fn write_value(value: Json, out: list[byte]) -> None:
    match value:
        None => write_text('null', out)
        flag: bool => write_text(flag ? 'true' : 'false', out)
        number: int64 => write_text(string(number), out)
        number: float64 => write_text(string(number), out)
        text: string => write_quoted(text, out)
        items: list[Json] => write_items(items, out)
        fields: map[string, Json] => write_fields(fields, out)

# The UTF-8 of the characters, without a list of them in between
fn write_text(text: string, out: list[byte]) -> None:
    for letter in text:
        write_character(int32(letter), out)

fn write_character(code: int32, out: list[byte]) -> None:
    if code < 0x80:
        out.append(byte(code))
        return
    if code < 0x800:
        out.append(byte(0xc0 | (code >> 6)))
    else:
        if code < 0x10000:
            out.append(byte(0xe0 | (code >> 12)))
        else:
            out.append(byte(0xf0 | (code >> 18)))
            out.append(byte(0x80 | ((code >> 12) & 0x3f)))
        out.append(byte(0x80 | ((code >> 6) & 0x3f)))
    out.append(byte(0x80 | (code & 0x3f)))

# The escapes of `quoted` in std/formats/document.sl
fn write_quoted(text: string, out: list[byte]) -> None:
    out.append(b'"')
    for letter in text:
        let code = int32(letter)
        let escape = match code:
            34 => b'"'
            92 => b'\\'
            10 => b'n'
            13 => b'r'
            9 => b't'
            8 => b'b'
            12 => b'f'
            _ => byte(0)
        if escape != byte(0):
            out.append(b'\\')
            out.append(escape)
        else if code < 32:
            write_text('\\u00', out)
            out.append(hex_of(code >> 4))
            out.append(hex_of(code & 15))
        else:
            write_character(code, out)
    out.append(b'"')

fn hex_of(value: int32) -> byte:
    return byte(value < 10 ? value + 48 : value + 55)

fn write_items(items: list[Json], out: list[byte]) -> None:
    out.append(b'[')
    let first = true
    for item in items:
        if not first:
            out.append(b',')
        first := false
        write_value(item, out)
    out.append(b']')

fn write_fields(fields: map[string, Json], out: list[byte]) -> None:
    out.append(b'{')
    let first = true
    for name, item in fields:
        if not first:
            out.append(b',')
        first := false
        write_quoted(name, out)
        out.append(b':')
        write_value(item, out)
    out.append(b'}')

fn written(value: Json) -> list[byte]:
    let out: list[byte] = []
    write_value(value, out)
    return out

record Payload:
    records: list[User]
    value: Json
    text: string
    data: list[byte]

# small has one record and large has 100
fn payload_of(name: string) -> Result[Payload, Error]:
    let records = users(name == 'large' ? 100 : 1)
    let value = records.to_json()
    let text = try json.dump(value)
    return Ok(Payload { records: records, value: value, text: text, data: encoding.utf8(text) })

fn answer(operation: string, payload: Payload) -> Result[http.Response, Error]:
    if operation == 'respond':
        return Ok(try http.json(payload.records))
    if operation == 'respond_ready':
        return Ok(try http.json(payload.value))
    if operation == 'respond_headers':
        return Ok(try http.json(payload.value, headers={'content-type': 'application/problem+json', 'x-id': '7'}))
    # The response and its header alone
    return Ok(http.bytes(payload.data, headers={'content-type': 'application/json'}))

fn step(operation: string, payload: Payload) -> Result[int64, Error]:
    if operation == 'to_json':
        let value = payload.records.to_json()
        return Ok(value is list[Json] ? int64(len(value)) : 0)
    if operation == 'dump':
        return Ok(int64(len(try json.dump(payload.value))))
    if operation == 'encode':
        return Ok(int64(len(encoding.utf8(payload.text))))
    if operation == 'write':
        return Ok(int64(len(written(payload.value))))
    let response = try answer(operation, payload)
    return Ok(int64(response.status) + response.length)

async fn main() -> Result[None, Error]:
    let args = env.args()
    let operation = args.get(0)
    let payload = try payload_of(args.get(1))
    let count = int64(args.get(2))
    let total: int64 = 0
    for _ in 0..count:
        total += try step(operation, payload)
    if operation == 'to_json':
        print(try json.dump(payload.records.to_json()))
    else if operation == 'dump':
        print(try json.dump(payload.value))
    else if operation == 'encode':
        print(try encoding.from_utf8(encoding.utf8(payload.text)))
    else if operation == 'write':
        print(try encoding.from_utf8(written(payload.value)))
    else:
        let response = try answer(operation, payload)
        print(response.headers.get('content-type', ''))
        print(response.headers.get('x-id', '-'))
        print(try await response.text())
    print(total)
    return Ok(None)
