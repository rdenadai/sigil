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
    else:
        let response = try answer(operation, payload)
        print(response.headers.get('content-type', ''))
        print(response.headers.get('x-id', '-'))
        print(try await response.text())
    print(total)
    return Ok(None)
