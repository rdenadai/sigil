# Read a JSON document straight into records, and write records as JSON.

import std.formats.json as json
from std.formats.json import FromJson, Json, JsonError, ToJson

type Port = int32 where 1 <= value <= 65535

@derive(FromJson, ToJson)
record Address:
    host: string
    port: Port = 80

# The name of the variant is its text in a document.
enum Zone:
    Europe
    America

@derive(FromJson, ToJson)
record Server:
    name: string
    address: Address
    note: Option[string]
    zone: Zone = Zone.Europe
    tags: list[string] = []

@derive(FromJson, ToJson)
record Range:
    low: int32
    high: int32
    invariant low <= high

# A class writes the two methods itself, and chooses the form.
class Color:
    pub name: string

    fn new(self, name: string):
        self.name = name

    pub static fn from_json(value: Json) -> Result[Color, JsonError]:
        return match value:
            name: string => Ok(Color(name))
            _ => Err(JsonError { message: 'a color is a text' })

    pub fn to_json(self) -> Json:
        return self.name

fn again[T: FromJson & ToJson](text: string) -> Result[string, JsonError]:
    return json.dump(try json.parse_as[T](text))

fn show[T: FromJson & ToJson](text: string) -> None:
    match again[T](text):
        Ok(written) => print(written)
        Err(error) => print(error.message)

fn main() -> Result[None, Error]:
    let server = try json.parse_as[Server]('{"name": "web", "address": {"host": "::1"}, "new": true}')
    print(server)
    print(try json.dump(server))
    print(try json.dump([server.address], indent=2))

    show[Server]('{"name": "web"}')
    show[Server]('{"name": "web", "address": {"host": null}}')
    show[Server]('{"name": "web", "address": {"host": "a", "port": 70000}}')
    show[Server]('{"name": "web", "address": {"host": "a"}, "tags": ["x", 2]}')
    show[Server]('{"name": "web", "address": {"host": "a"}, "zone": "America"}')
    show[Server]('{"name": "web", "address": {"host": "a"}, "zone": "Mars"}')
    show[Range]('{"low": 5, "high": 1}')
    show[Range]('{"low": 5, "high": 3000000000}')
    show[map[string, list[Color]]]('{"warm": ["red", "orange"]}')
    show[list[Color]]('["red", 4]')
    return Ok(None)
