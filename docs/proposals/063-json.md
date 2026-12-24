---
sep: 063
status: proposed
proposed: 2026-12-24
approved:
implemented:
superseded-by:
---

# JSON

> **Status:** proposed. Answers #200 in two stages. The first needs nothing new in the
> language; the second extends `@derive` ([SEP-058](058-core-protocols.md)).

## Motivation

Configuration files and web services speak JSON, and a Sigil program can neither read nor
write it. Python shows how small the calls can be: `json.loads` and `json.dumps`. It also
shows what goes wrong without types: a key that is not there, a number that lost digits,
and `NaN` in a file that no other program reads.

## Stage 1: values

`std.json` has one type for any document, an enum ([SEP-049](049-sum-types.md)):

```sigil
export enum Json:
    Null
    Boolean { value: bool }
    Integer { value: int64 }
    Number { value: float64 }
    Text { value: string }
    Items { values: list[Json] }
    Fields { values: map[string, Json] }
```

`Items` is a JSON array and `Fields` a JSON object. `Array`, `Object`, `List`, and `Map` are
reserved words of Sigil and cannot name a variant.

```sigil
import std.json as json
from std.json import Json

fn main() -> Result[None, Error]:
    let person = try json.parse('{"name": "Ana", "age": 41}')
    print(try json.get_text(person, 'name'))         # Ana
    print(try json.get_integer(person, 'age') + 1)   # 42

    let order = Json.Fields { values: {
        'id': Json.Integer { value: 7 },
        'tags': Json.Items { values: [Json.Text { value: 'new' }] },
    } }
    print(try json.write(order))                     # {"id":7,"tags":["new"]}
    print(try json.write(order, indent=2))
    return Ok(None)
```

| Function | Result |
|---|---|
| `parse(text: string)` | `Result[Json, JsonError]` |
| `write(value: Json, indent: int32 = 0)` | `Result[string, JsonError]` |
| `get(value, name)` | `Result[Json, JsonError]`, one field of an object |
| `get_text`, `get_boolean`, `get_integer`, `get_number`, `get_items` | the same for a field of one type: `string`, `bool`, `int64`, `float64`, `list[Json]` |

The `get` functions make the common case one line with a useful error:
`expected an integer in 'age' but got a text`, or `no field 'age'`. `get_number` takes an
`Integer` too, when a `float64` holds it exactly. For all else there is `match`:

```sigil
fn describe(value: Json) -> string:
    return match value:
        Null => 'nothing'
        Text { value } => value
        Items { values } => `{values.len()} items`
        _ => 'something else'
```

### Reading

The reader accepts RFC 8259 and nothing more: no comments, no comma after the last item,
no single quotes, no `NaN`, no text after the document, and no byte order mark.

- **Numbers.** Digits without a fraction and an exponent are an `Integer`. All others are a
  `Number`, the nearest `float64`. An integer that does not fit in an `int64`, and a number
  over the largest `float64`, are errors: the program would see another value than the file
  has. `-0` is the `Integer` 0.
- **The same key twice** in one object is an error. The standard leaves it open, and readers
  that take the first and readers that take the last then see two different documents.
- **Text.** `\u` escapes in a pair make one character. Half of a pair is an error, because a
  Sigil string has no surrogates. `\u0000` is a character like the others.
- **Depth.** At most 128 levels, so that a hostile text cannot use up the stack.
- **Order.** The fields keep the order of the text, as every `map` does, and `==` ignores
  the order.
- **Size.** There is no limit: the text is in memory already.

### `JsonError`

```sigil
export record JsonError:
    message: string
    line: int64
    column: int64
```

The line and the column start at 1, and the column counts characters. They are part of the
message too: `line 3, column 14: expected ',' or '}' but got a text`. An error that comes from a
value and not from a text, such as those of `get`, has 0 in both.

### Writing

- Without `indent` there are no spaces. With it, each item goes on its own line. An empty
  array or object is `[]` or `{}`.
- Only `"`, `\`, and the characters below U+0020 are escaped. Everything else is written as
  UTF-8.
- A `Number` uses the shortest text that reads back to the same value
  ([SEP-008](008-builtins.md)), with `.0` when it has no fraction: `Number { value: 2.0 }`
  gives `2.0`, which is a `Number` again when it is read.
- NaN and infinity have no JSON form. They are the only error of `write`, next to more than
  128 levels, which `parse` could not read.

So `parse(write(x))` is `x`, for each `x` that `write` accepts.

## Stage 2: records

With stage 1, a program turns a document into a record by hand:

```sigil
record Address:
    city: string

record Person:
    name: string
    address: Address

fn address(value: Json) -> Result[Address, JsonError]:
    return Ok(Address { city: try json.get_text(value, 'city') })

fn person(value: Json) -> Result[Person, JsonError]:
    return Ok(Person {
        name: try json.get_text(value, 'name'),
        address: try address(try json.get(value, 'address')),
    })
```

This is safe and dull. `@derive` can write it:

```sigil
import std.json as json
from std.json import FromJson, ToJson

@derive(FromJson, ToJson)
record Person:
    name: string
    age: int32
    email: Option[string]

fn main() -> Result[None, Error]:
    let person = try json.read[Person](text)
    print(try json.write(person))
    return Ok(None)
```

- `FromJson` requires `static fn from_json(value: Json) -> Result[Self, JsonError]`, and
  `ToJson` requires `fn to_json(self) -> Json`. A class can have them by hand, and a function
  can ask for them as a bound.
- `read[T: FromJson](text)` is `parse` and then `T.from_json`. `write` accepts every
  `ToJson`, and `Json` is one, so the calls of stage 1 stay valid.
- `bool`, the numbers, `string`, `Option`, `list`, `map[string, T]`, and `Json` have both
  protocols when their parts have them.
- Names are the names of the fields. A field that is missing takes its declared default, or
  `None` for an `Option`; otherwise it is an error. A field that the record does not know is
  ignored, so that a service can add one.
- A number that does not fit the type of the field is an error, and so is a value that breaks a
  refinement ([SEP-048](048-refinement-types.md)) or an invariant.
- The message has the path: `address.city: expected a text but got null`.

**What is new in the language.** Today `@derive` knows a fixed list of protocols of
`std.core`, and answers `E0410` for any other. It must learn two protocols of another module.
A record cannot declare a method, so it gets the two through `@derive` only, as it gets
`Addable`. `comptime` is no way around: it computes values and cannot see the fields of a type
([SEP-051](051-compile-time-execution.md)).

Stage 2 starts after stage 1 is in use, and can change without breaking it.

## Implementation notes

- `src/std/json.sl` in Sigil, over the bytes of the text. Every function is `pure`, so
  `comptime json.parse(...)` checks a fixed document when the program is built. C only if a
  measurement asks for it: the goal is 20 MB/s with `--optimize`.
- Tests: the JSONTestSuite of Nicolas Seriot (the `y_` and `n_` files, and one decision for each
  `i_` file), the limits of `int64`, every number text of the float tests, round trips from a
  property test, and memory checks on errors in the middle of a deep value.

## Alternatives considered

- **`json.parse[T]` only, without `Json`.** Documents whose shape is not known then have no
  type, and it needs the language change first.
- **One `Number` with the text of the number.** Nothing is lost, and every program has to
  convert it.
- **A `float64` for all numbers**, as in JavaScript. It changes the ids of many services.
- **The last key wins**, as in Python and JavaScript. See above.
- **A class with methods**, `person.text('name')`. Shorter calls, but no `match`, no `==` by
  content for free, and no value in a record or for a worker.

## Open questions

| Question | Recommendation |
|---|---|
| An integer over `int64`: an error, or a `Number` that is not exact? | an error |
| The same key twice: an error, or the last one? | an error |
| NaN in `write`: an error, or `null`? | an error; `null` loses it without a word |
| Unknown fields in stage 2: ignored, or an error? | ignored |

## Not included

- Reading and writing in pieces, and JSON Lines. For the latter, `parse` each line.
- Options to accept comments, or to sort the fields.
- In stage 2: other names for fields, enums, and dates.
- JSON Schema and JSON Pointer.

## See also

- [SEP-058: Core Protocols](058-core-protocols.md)
- [SEP-061: Errors of the Standard Library](061-errors-of-the-standard-library.md)
