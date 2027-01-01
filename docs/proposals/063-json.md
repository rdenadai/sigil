---
sep: 063
status: implemented
proposed: 2026-12-24
approved: 2026-12-24
implemented: 2026-12-24
superseded-by:
categories: [serialization]
depends-on: [009, 061]
related: [051, 065, 075]
---

# JSON

> **Status:** implemented. Answers #200 in two stages. The first
> gives maps and needs one small addition to the language: a union that contains itself. The second
> gives records and extends `@derive` ([SEP-058](058-core-protocols.md)).

**Guide:** [`std.formats.json`](../lang/std/formats/json.md). **Example:** [`28-json-values.sl`](../examples/02-intermediate/28-json-values.sl), [`28b-json-documents.sl`](../examples/02-intermediate/28b-json-documents.sl), [`28c-json-records.sl`](../examples/02-intermediate/28c-json-records.sl).

## Motivation

Configuration files and web services speak JSON, and a Sigil program can neither read nor
write it. Python shows how small the calls can be: `json.loads` and `json.dumps`. It also
shows what goes wrong without types: a key that is not there, a number that lost digits,
and `NaN` in a file that no other program reads.

A JSON object is a `map`, and it comes back as one. There is no JSON class to learn: the
program reads and changes the document with what it already knows about maps, lists, strings,
and numbers.

## Stage 1: maps

```sigil
import std.formats.json as json
from std.formats.json import Json

fn main() -> Result[None, Error]:
    let person = try json.parse('{"name": "Ana", "age": 41}')   # map[string, Json]
    print(`Hello, {person.get('name')}!`)        # Hello, Ana!
    person.set('age', 42)
    person.set('tags', ['new', 'gift'])
    print(try json.dump(person))                 # {"name":"Ana","age":42,"tags":["new","gift"]}

    let order: map[string, Json] = {
        'id': 7,
        'paid': true,
        'note': None,
        'address': {'city': 'Rio', 'number': 10},
    }
    print(try json.dump(order, indent=2))
    return Ok(None)
```

`Json` is a name for the ordinary types that a JSON value can have, not a new kind of value:

```text
Json = Option[Union[bool, int64, float64, string, list[Json], map[string, Json]]]
```

| JSON | Sigil |
|---|---|
| object | `map[string, Json]` |
| array | `list[Json]` |
| string | `string` |
| number | `int64`, or `float64` when it has a fraction or an exponent |
| `true`, `false` | `bool` |
| `null` | `None` |

| Function | Result |
|---|---|
| `parse(text: string)` | `Result[map[string, Json], JsonError]`; a document that is not an object is an error |
| `parse_value(text: string)` | `Result[Json, JsonError]`, for a document of any form, such as an array |
| `dump(value: Json, indent: int32 = 0)` | `Result[string, JsonError]`; a `map[string, Json]` is a `Json` |

### Reading and changing a field

There is one `get` and one `set`, those of every map. The value decides its type:

- `person.set('age', 42)` stores a number, `person.set('tags', ['new'])` a list, and
  `person.set('note', None)` a `null`. The program never names the JSON type.
- `person.get('age')` gives the value that is there, with the type that it has. A field that is
  missing gives `None`, or the fallback: `person.get('age', 0)`.

A template and `print` take the value as it is. Where one type is needed, a check gives it, as for
any other `Option` and `Union` ([SEP-043](043-union-type-patterns.md)):

```sigil
let age = person.get('age')
if age is int64:
    print(age + 1)

let name = match person.get('name'):
    text: string => text
    _ => 'nobody'
```

A document with a known form does not need these checks: stage 2 reads it into a record, and
every field has its type.

### What is new in the language

Everything above works today, up to a fixed depth, with two exceptions.

1. **A union that contains itself**, because `Json` has no last level. The compiler gets this one
   type, under the name that `std.formats.json` exports. `Json` is equal to its union, one level at a
   time: it converts, narrows, and matches with the rules that the union has. It takes no more
   memory than a union of today, because a list and a map are references. A program still cannot
   declare such a name itself: `type Name = B` without `where` stays an error
   ([SEP-048](048-refinement-types.md)). If other types need it, a SEP of its own can open it.
2. **`get` with one argument.** `map.get` always needed a fallback. For every map whose
   values are an `Option`, not only for JSON, the fallback becomes `None` when it is left out.
   [SEP-079](079-one-rule-for-get-and-remove.md) then gave `get(key)` to every map.

The rules that follow from the first point:

- **Conversion.** Everything that converts to a part of the union becomes a `Json` where one is
  expected: an `int32`, a `list[string]`, a `map[string, int64]`, a union with fewer members, an
  `Option[string]`. An integer becomes an `int64`, and a `float32` a `float64`. No value fits two
  parts, so no literal is ambiguous. A tuple, a `set`, a `char`, and an object do not convert.
- **Comparison.** `order.get('id') == 7` and `order.get('tags') == ['a', 'b']` compare with a plain value, as for
  any other `Option` or union ([SEP-043](043-union-type-patterns.md#comparison)). A missing field
  is not equal to 7. A field with `7.0` is a `float64` and not equal to `7`, as in `7 in items`.
- **No order and no hash.** A list and a map can change, so a `Json` is no map key and no set element.
- **Depth.** A copy, a text, `==`, and the release of a value call themselves for each level.
  10,000 levels fit in the stack of `main`. A value that is too deep, or a copy in a `Task` or a
  worker, whose stack is smaller, ends the program with `Runtime error: stack overflow`.
- **A value that contains itself**, as after `order.set('self', order)`, is allowed, as for an
  object ([SEP-009](009-collections.md)). Its memory is not released before the program ends, and a
  copy, a text, or `==` of it ends the program with `Runtime error: stack overflow`.
- **`comptime`.** A `comptime` function can use a `Json`, but its result cannot be one (E0407), as
  for any other union.

### Reading

The reader accepts RFC 8259 and nothing more: no comments, no comma after the last item,
no single quotes, no `NaN`, no text after the document, and no byte order mark.

- **Numbers.** Digits without a fraction or an exponent are an `int64`. All others are the
  nearest `float64`. An integer that does not fit in an `int64`, and a number
  over the largest `float64`, are errors: the program would see another value than the file
  has. A number too small for a `float64` is 0.0. `-0` is the `int64` 0, and `-0.0` a `float64`.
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
value and not from a text, such as those of `dump`, has 0 in both.

There is no `reason`, which [SEP-061](061-errors-of-the-standard-library.md) asks for only when a
program would act differently for two failures. The line and the column are what an editor or a
form needs. `main` can return the error as an `Error`.

### Writing

- Without `indent` there are no spaces. With it, each item goes on its own line. An empty
  array or object is `[]` or `{}`.
- Only `"`, `\`, and the characters below U+0020 are escaped. Everything else is written as
  UTF-8.
- A `float64` uses the shortest text that reads back to the same value
  ([SEP-008](008-builtins.md)), with `.0` when it has no fraction: `2.0` gives `2.0`, which is
  a `float64` again when it is read.
- NaN and infinity have no JSON form. They are the only error of `dump`, next to more than
  128 levels, which `parse` could not read.

So `parse_value(dump(x))` is equal to `x`, for each `x` that `dump` accepts.

## Stage 2: records

With stage 1, a program turns a map into a record by hand, one check for each field:

```sigil
record Address:
    city: string

fn address(fields: map[string, Json]) -> Option[Address]:
    return match fields.get('city'):
        city: string => Address { city: city }
        _ => None
```

This is safe and dull. `@derive` can write it:

```sigil
import std.formats.json as json
from std.formats.json import FromJson, ToJson

@derive(FromJson, ToJson)
record Person:
    name: string
    age: int32
    email: Option[string]

fn main() -> Result[None, Error]:
    let person = try json.parse_as[Person](text)
    print(try json.dump(person))
    return Ok(None)
```

- `FromJson` requires `static fn from_json(value: Json) -> Result[Self, JsonError]`, and
  `ToJson` requires `fn to_json(self) -> Json`. A class writes them by hand, and a function
  can ask for them as a bound. They speak of a `Json` and never of a text, so another format with
  the same values, such as TOML, can use them.
- `parse_as[T: FromJson](text)` is `parse_value` and then `T.from_json`. `dump[T: ToJson](value: T)`
  accepts every `ToJson`, and `Json` is one, so the calls of stage 1 stay valid.
- `None`, `bool`, the numbers, `string`, `Option`, `list`, `map[string, T]`, and `Json` have both
  protocols when their parts have them. A field of another type is `E0410` at the field.
- An enum whose variants have no fields has both without a `@derive`, as a text with the name of the
  variant. An unknown name is an error with the names that exist. An enum with a variant that has fields has
  neither: many forms are possible, and none is the usual one. `FromRow` and `Settings` follow the same rule.
- Names are the names of the fields. A field that is missing takes its declared default, or
  `None` for an `Option` and for the type `None`; otherwise it is an error. A field that the record does not know is
  ignored, so that a service can add one. A default runs only when the field is missing.
- A number that does not fit the type of the field is an error, and so is a value that breaks a
  refinement ([SEP-048](048-refinement-types.md)) or an invariant. None of them stops the program.
- **The path.** The message starts with it, `address.city: expected a text but got null` or
  `tags[2]: ...`, and the new field `path` of `JsonError` has it alone. `line` and `column` are 0
  there: the text is gone when the record is made, and a place in every `Json` would cost memory
  for each value of each document. All fields but `message` have a default, for handwritten methods.

**A literal in `dump`.** `dump` has a type parameter, so nothing tells the literal in
`dump({'id': 7, 'note': None})` that it is a `Json`, and a map with both types is an error. So a
literal for a parameter `T: ToJson` is a `Json`: a list, a map, a number, a text, `true`, `false`,
or `None`, also as a branch of `a ? b : c`. The exception is a list or a map with a value that is
known not to fit: a name, a chain of fields, a call of a function, or a record literal whose type does
not convert to `Json`. So `dump([person])` is a `list[Person]`. A value that is not a literal and has
no `to_json`, but converts to `Json`, becomes one too, as a `Union[int64, string]` does.

**What is new in the language.** `@derive` knew a fixed list of protocols of
`std.language.core`. It now knows these two of `std.formats.json`, once the file imports them, and it is not a way
to add others. A record cannot declare a method, so it gets the two through `@derive` only, as it gets
`Addable`. `comptime` is no way around: it computes values and cannot see the fields of a type
([SEP-051](051-compile-time-execution.md)).

The compiler writes two functions for a record, as source in the module of the record
(`src/analyzer/json_methods/`). `x.to_json()` and `T.from_json(value)` call the function that belongs to
the type: that of the record, or one of `std.formats.json`, such as `list_from_json[T]`. Ownership, purity, and
generics need no rule of their own.

**Limits.**

- A class cannot derive the two. Its fields are private and its `new` can do more than fill them,
  so its author decides the form.
- A record cannot hold an object (E0381), so a class with the two methods is a part of a document next to
  records, not inside one. `Date` ([SEP-067](067-dates.md)) and `Secret` ([SEP-075](075-settings.md)) are the
  exceptions: their objects never change, like the collections of `std.data.collections`.
- A record cannot contain itself, not even through `Option` or `list` (E0379). A tree is a `Json`.
- Generic code does not check a refinement, so `parse_as[Port]` and `parse_as[Box[Port]]` are errors. A
  field of the type `Port`, `list[Port]`, `Option[Port]`, or `map[string, Port]` is checked.
- A record is no value of the protocol type `ToJson`, as with arithmetic: take it with
  `[T: ToJson]`. An object of a class is one.

## Implementation notes

- `src/std/formats/json.sl` in Sigil, over the bytes of the text. Every function is `pure`, except where
  `parse_as` and `dump` run code of the program that is not. So a `comptime` function can parse a fixed document when the program is built, and return a `bool` or a
  record of plain values. The `Json` itself cannot be its result.
- C only if a measurement asks for it. The goal of 20 MB/s with `--optimize` is met: `parse_value`
  reads a document of 5.2 MB, made of the files of nativejson-benchmark, at 27 MB/s, and 17 MB/s
  for the one of them that is almost only numbers with 17 digits.
- Tests: the JSONTestSuite of Nicolas Seriot (the `y_` and `n_` files, and one decision for each
  `i_` file; its two `y_` files with a repeated key are errors here), the limits of `int64`, every number text of the float tests, round trips from a
  property test, and memory checks on errors in the middle of a deep value.

## Alternatives considered

- **An enum `Json` with a variant for each form.** It needs nothing new in the language, and the
  first text of this SEP had it. But a program would write `Json.Text { value: 'new' }` for
  `'new'`, and a document would not be a map: two worlds with a conversion between them.
- **`json.parse[T]` only, without `Json`.** Documents whose shape is not known then have no
  type.
- **`parse` for every form of document.** Most documents are objects, and each program would
  first have to ask whether it got a map. `parse_value` is there for the others.
- **One number type with the text of the number.** Nothing is lost, and every program has to
  convert it.
- **A `float64` for all numbers**, as in JavaScript. It changes the ids of many services.
- **The last key wins**, as in Python and JavaScript. See above.
- **One function for each type of a field**, `get_text`, `get_integer`, and so on. More names to
  learn than the one `get` of a map, and stage 2 does the same for a whole document.
- **A class, or a type under `map`, with methods**: `person.text('name')`. Another type to learn,
  and a map of the program would need a conversion.
- **`read` and `write`** as names. In `std.files.io` they work on files, and these work on a text.

## Decisions

| Question | Decision |
|---|---|
| An integer over `int64` | an error, not a `float64` that is not exact |
| A type that contains itself | only `Json` for now |
| The same key twice | an error |
| NaN in `dump` | an error; `null` loses it without a word |
| Unknown fields in stage 2 | ignored |
| `line` and `column` of an error in a record | 0, and `path` names the field |
| `@derive` for a class or an enum | an error; a class writes the two methods, and an enum of names has them |
| `parse_as` and `dump` with a method that is not pure | allowed; the call is then not pure either |

## Not included

- Reading and writing in pieces, and JSON Lines. For the latter, `parse` each line.
- Options to accept comments, or to sort the fields.
- Other names for fields and variants, and enums with fields in a variant.
- JSON Schema and JSON Pointer.

## See also

- [SEP-058: Core Protocols](058-core-protocols.md)
- [SEP-061: Errors of the Standard Library](061-errors-of-the-standard-library.md)

## Revision history

### Update — 2026-12-28

- Recorded collection and error prerequisites and linked TOML, settings and
  compile-time decoding.
