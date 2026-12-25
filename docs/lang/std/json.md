# `std.json`: JSON

**Status: partial.** Reading and writing documents works. Reading one straight into a
record is planned.

A JSON object is an ordinary `map`, and an array is a `list`. `parse` reads a text, and `dump`
writes one:

```sigil
import std.json as json

fn main() -> Result[None, Error]:
    let person = try json.parse('{"name": "Ana", "age": 41}')
    person.set('age', 42)
    person.set('tags', ['new', 'gift'])
    print(try json.dump(person))
    return Ok(None)
```

This prints `{"name":"Ana","age":42,"tags":["new","gift"]}`. For a file, use
`json.parse(try fs.read_text(path))` with [`std.fs`](fs.md). Complete programs:
[`28b-json-documents.sl`](../../examples/02-intermediate/28b-json-documents.sl) and
[`28-json-values.sl`](../../examples/02-intermediate/28-json-values.sl).

## Functions

```text
fn parse(text: string) -> Result[map[string, Json], JsonError]
fn parse_value(text: string) -> Result[Json, JsonError]
fn dump(value: Json, indent: int32 = 0) -> Result[string, JsonError]
```

- `parse` takes a document that is an object, as most are. `parse_value` takes one of any
  form, such as an array.
- `dump` writes everything on one line. With `indent`, each item gets its own line, with that
  many spaces for each level. `parse_value` reads the text back to an equal value.
- All three are [pure](../04-expert/12-pure-functions.md), so a function with a fixed document can
  run in the compiler, with [`comptime`](../04-expert/18-comptime.md). The `Json` itself cannot be
  the result of a `comptime`: return a number, a list, or a record made from it.

## Reading and changing a field

`get` and `set` are those of every map. `get(key)` gives `None` for a field that is missing. The
type of a field is known only when the program runs, so a check comes before its use:

```sigil
import std.json as json
from std.json import Json

fn name_of(person: map[string, Json]) -> string:
    return match person.get('name'):
        text: string => text
        _ => 'nobody'

fn main() -> Result[None, Error]:
    let person = try json.parse('{"age": 41}')
    let age = person.get('age')
    if age is int64:
        person.set('age', age + 1)
    print(person)
    print(name_of(person))
    print(person.get('email', 'no email'))
    return Ok(None)
```

This prints `{age: 42}`, `nobody`, and `no email`. `null` is `None` too; use
`'name' in person` to tell it from a missing field.

## The type `Json`

`Json` is equal to `Option[Union[bool, int64, float64, string, list[Json], map[string, Json]]]`:

| JSON | Sigil |
|---|---|
| object | `map[string, Json]` |
| array | `list[Json]` |
| string | `string` |
| number | `int64`, or `float64` when it has a fraction or an exponent |
| `true`, `false` | `bool` |
| `null` | `None` |

It follows the rules of an [`Option` and a `Union`](../02-intermediate/07-match.md).
A `match` or `is` finds the type that a value has:

```sigil
from std.json import Json

fn describe(value: Json) -> string:
    return match value:
        None => 'nothing'
        flag: bool => `the flag {flag}`
        number: int64 => `the number {number}`
        real: float64 => `the real {real}`
        text: string => `the text {text}`
        items: list[Json] => `{len(items)} items`
        fields: map[string, Json] => `{len(fields)} fields`
```

A value whose type fits a part of the union becomes a `Json` where one is expected: an
`int32`, a `list[string]`, a `map[string, int64]`, an `Option[string]`.

Compare a `Json` with a plain value directly:

```sigil
import std.json as json

fn main() -> Result[None, Error]:
    let person = try json.parse('{"age": 41, "tags": ["new"], "score": 2.0}')
    print(person.get('age') == 41)          # true
    print(person.get('tags') == ['new'])    # true
    print(person.get('city') == 'Rio')      # false: there is no such field
    print(person.get('score') == 2)         # false: 2.0 in the document is a float64
    print(person.get('score') == 2.0)       # true
    return Ok(None)
```

A value of another type is not equal, so the result is false and never an error at run time. To
use the value after the test, take it out as `describe` does. A `Json` has no order and cannot be a
map key.

A map or a list can hold itself, as after `order.set('self', order)`. Printing, copying, or
comparing such a value ends the program with `Runtime error: stack overflow`. So does a value of
many thousands of levels; 10,000 fit.
`dump` gives an error for both instead.

## What is an error

`JsonError` is a record:

| Field | Value |
|---|---|
| `message: string` | the place and the problem, as in `line 3, column 14: expected ',' or '}' but got a text` |
| `line: int64`, `column: int64` | the place, from 1. The column counts characters. Both are 0 in an error of `dump` |

`parse` accepts the JSON standard, RFC 8259, and nothing more: no comments, no comma after the
last item, no single quotes. These are errors too, because the program would see something
else than the document says:

- an integer that an `int64` cannot hold, and a number over the largest `float64`;
- the same key twice in one object;
- half of a pair of `\u` escapes.

`dump` has an error for NaN and infinity, which JSON cannot write. Both accept at most 128
values inside each other.

[Standard library](README.md)

Designed in: [SEP-063: JSON](../../proposals/063-json.md).
