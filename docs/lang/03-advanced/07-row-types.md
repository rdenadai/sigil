# Row Types

**Status: implemented.** See [SEP-030](../../proposals/030-row-polymorphism.md).

A row type lists the record fields a function needs. Any record with those
fields can be passed, without declaring a protocol first.

```sigil
record Person:
    name: string
    age: int32

record Pet:
    name: string

fn greet(value: { name: string, ... }) -> string:
    return `Hello {value.name}`

fn main() -> None:
    print(greet(Person { name: 'Ana', age: 30 }))
    print(greet(Pet { name: 'Rex' }))
```

## Forms

- `{ name: string, ... }` is an open row: the record needs a `name: string`
  field and may have more fields.
- `{ name: string }` is a closed row: the record must have exactly these fields.
- `{ name: string, ...R }` is a row tail. Declare `R` as `[R: row]` on the
  function. `R` stands for the caller's record type, so a function can return
  the same record it received:

```sigil
fn announce[R: row](value: { name: string, ...R }) -> { name: string, ...R }:
    print(`Next: {value.name}`)
    return value
```

`let same: Person = announce(person)` keeps the `Person` type.

## Rules

- Only records satisfy rows. Classes, unions and protocol values do not.
- A field must have the same type in the record and in the row.
- Field order does not matter, and a trailing comma is allowed.
- A row value exposes only its listed fields, and they are read-only. A list,
  set or map held in a row field cannot be changed either.
- Rows work in parameters, returns, locals, `list`, `set`, `map`, `array`,
  `Option`, tuples and `Callable` types. They are not allowed as record, class
  or protocol field types, or as `Union` members.
- `==` is true only when both values hold the same record type and the records
  are equal.
- `value is Person` and `Person` type patterns are rejected on row values. Use a
  row tail to keep the record type instead.

The complete program is
[`16c-row-types.sl`](../../examples/03-advanced/16c-row-types.sl).

[Previous: Generics](06-generics.md) | [Advanced](README.md) | Next: [Expert](../04-expert/README.md)

Designed in: [SEP-030: Row Polymorphism](../../proposals/030-row-polymorphism.md).
