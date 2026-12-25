# `std.formats.json`: JSON

**Status: implemented.**

A JSON object is an ordinary `map`, and an array is a `list`. `parse` reads a text, and `dump`
writes one:

```sigil
import std.formats.json as json

fn main() -> Result[None, Error]:
    let person = try json.parse('{"name": "Ana", "age": 41}')
    person.set('age', 42)
    person.set('tags', ['new', 'gift'])
    print(try json.dump(person))
    return Ok(None)
```

This prints `{"name":"Ana","age":42,"tags":["new","gift"]}`. For a file, use
`json.parse(try fs.read_text(path))` with [`std.files.fs`](../files/fs.md). Complete programs:
[`28b-json-documents.sl`](../../../examples/02-intermediate/28b-json-documents.sl),
[`28c-json-records.sl`](../../../examples/02-intermediate/28c-json-records.sl), and
[`28-json-values.sl`](../../../examples/02-intermediate/28-json-values.sl).

## Functions

```text
fn parse(text: string) -> Result[map[string, Json], JsonError]
fn parse_value(text: string) -> Result[Json, JsonError]
fn parse_as[T: FromJson](text: string) -> Result[T, JsonError]
fn dump[T: ToJson](value: T, indent: int32 = 0) -> Result[string, JsonError]
```

- `parse` takes a document that is an object, as most are. `parse_value` takes one of any
  form, such as an array.
- `parse_as` gives a [record](#records), or any other type with `FromJson`.
- `dump` takes a `Json`, a record, or any other type with `ToJson`. It writes everything on one
  line. With `indent`, each item gets its own line, with that
  many spaces for each level. Reading the text back gives an equal value.
- `parse` and `parse_value` are [pure](../../04-expert/12-pure-functions.md), and so are the other two
  unless a class or a default prints or changes something. So a function with a fixed document can
  run in the compiler, with [`comptime`](../../04-expert/18-comptime.md). The `Json` itself cannot be
  the result of a `comptime`: return a number, a list, or a record made from it.

## Reading and changing a field

`get` and `set` are those of every map. `get(key)` gives `None` for a field that is missing. The
type of a field is known only when the program runs, so a check comes before its use:

```sigil
import std.formats.json as json
from std.formats.json import Json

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

## Records

`@derive(FromJson, ToJson)` lets a record come from a document and become one. The field names
are the names in the document:

```sigil
import std.formats.json as json
from std.formats.json import FromJson, ToJson

type Port = int32 where 1 <= value <= 65535

@derive(FromJson, ToJson)
record Address:
    host: string
    port: Port = 80

@derive(FromJson, ToJson)
record Server:
    name: string
    address: Address
    note: Option[string]

fn main() -> Result[None, Error]:
    let server = try json.parse_as[Server]('{"name": "web", "address": {"host": "::1"}}')
    print(server.address.port)
    print(try json.dump(server))
    return Ok(None)
```

This prints `80` and `{"name":"web","address":{"host":"::1","port":80},"note":null}`.

- These types have both protocols: `None`, which is `null`, `bool`, `byte`, every integer and float type, `string`,
  `Json`, and records that derive them. So do `Option[T]`, `list[T]`, and `map[string, T]` when
  `T` has them. A field of any other type is an error at the field.
- An [enum](../../03-advanced/08-enums.md) whose variants have no fields has both too: `Level.Debug` is
  `"Debug"` in the document. Another name is an error with all of them:
  `level: expected one of 'Info', 'Debug' but got a text`. An enum with a variant that has fields has neither.
- A missing field takes its declared default. Without one, an `Option` or a `None` is `None`, and any other
  field is an error. A field that the record does not have is ignored.
- A number must fit its type, and a [refinement](../../04-expert/15-refinement-types.md) and an
  [invariant](../../04-expert/14-contracts.md) must hold. If not, `parse_as` returns an error and the
  program goes on.
- The message says where: `address.port: Port requires 1 <= value <= 65535`, or
  `tags[1]: expected a text but got 2`.
- `parse_as` also takes a whole document of another type, such as `list[Server]` or
  `map[string, int64]`.
- `Person.from_json(value)` and `person.to_json()` work without a text, from and to a `Json`.

A class cannot derive the two. It writes them, and so chooses its form:

```sigil
from std.formats.json import Json, JsonError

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
```

Now `json.parse_as[list[Color]]` and `json.dump(color)` work. The two limits of every record hold here too:

- A field cannot hold an object of a class (`E0381`). The exceptions are a
  [`Date`](../chrono/date.md#dates-in-documents), which is its text in the document, and a
  [`Secret`](../system/settings.md#secrets), which is `***`.
- A record cannot contain itself, not even in an `Option` or a `list` (`E0379`). Use a `Json` for a tree.

A function asks for the protocols with a bound, as in `fn save[T: ToJson](value: T)`. A list or a
map written inside the call of `dump` is a `Json`, so `json.dump([1, 'x', None])` works. When it has
records inside, it needs one type for all its values: `json.dump([first, second])`.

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

It follows the rules of an [`Option` and a `Union`](../../02-intermediate/07-match.md).
A `match` or `is` finds the type that a value has:

```sigil
from std.formats.json import Json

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
import std.formats.json as json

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
| `line: int64`, `column: int64` | the place in the text, from 1. The column counts characters. Both are 0 when the text is JSON and the problem is a value, and in an error of `dump` |
| `path: string` | the field with the problem, as in `address.port` or `tags[1]`, or an empty text |

Only `message` has no default, so a class can return `JsonError { message: 'a color is a text' }`.

`parse` accepts the JSON standard, RFC 8259, and nothing more: no comments, no comma after the
last item, no single quotes. These are errors too, because the program would see something
else than the document says:

- an integer that an `int64` cannot hold, and a number over the largest `float64`;
- the same key twice in one object;
- half of a pair of `\u` escapes.

`dump` has an error for NaN and infinity, which JSON cannot write. Both accept at most 128
values inside each other.

[Standard library](../README.md)

Designed in: [SEP-063: JSON](../../../proposals/063-json.md).
