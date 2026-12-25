# Read, change, and write JSON documents. An object is an ordinary map.

import std.formats.json as json
from std.formats.json import Json, JsonError

# A field has the type that the document gives it, so a check comes before its use.
fn name_of(person: map[string, Json]) -> string:
    return match person.get('name'):
        text: string => text
        _ => 'nobody'

fn greet(text: string) -> Result[string, JsonError]:
    return Ok(`Hello, {name_of(try json.parse(text))}!`)

fn show(text: string) -> None:
    match greet(text):
        Ok(line) => print(line)
        Err(error) => print(error.message)

# Runs in the compiler: a wrong text here would stop the build.
pure fn ports() -> list[int64]:
    return match json.parse_value('[80, 443]'):
        Ok(value) => numbers(value)
        Err(_) => []

pure fn numbers(value: Json) -> list[int64]:
    let found: list[int64] = []
    if value is list[Json]:
        for item in value:
            if item is int64:
                found.append(item)
    return found

fn main() -> Result[None, Error]:
    show('{"name": "Ana", "age": 41}')
    show('{"age": 41}')
    show('{"name": "Ana",\n "age" 41}')
    show('[1, 2]')

    let person = try json.parse('{"name": "Ana", "age": 41}')
    let age = person.get('age')
    if age is int64:
        person.set('age', age + 1)
    person.set('tags', ['new', 'gift'])
    person.set('note', None)
    print(try json.dump(person))

    let order: map[string, Json] = {
        'id': 7,
        'price': 2.0,
        'address': {'city': 'São Paulo', 'lines': []},
    }
    print(try json.dump(order, indent=2))
    print((try json.parse(try json.dump(order))) == order)

    let broken: map[string, Json] = {'rate': float64('nan')}
    match json.dump(broken):
        Ok(text) => print(text)
        Err(error) => print(error.message)

    print(comptime ports())
    return Ok(None)
