---
sep: 030
status: implemented
proposed: 2026-09-21
approved: 2026-12-18
implemented: 2026-12-18
superseded-by:
categories: [type-system]
depends-on: [016]
related: [017, 038]
---
# Row Polymorphism

> **Status:** implemented

**Guide:** [Row Types](../lang/03-advanced/07-row-types.md). **Example:** [`16c-row-types.sl`](../examples/03-advanced/16c-row-types.sl).

## Motivation

Records are nominal immutable values ([SEP-016](016-records.md)). Many
functions only need a few named fields. A field-only protocol
([SEP-017](017-protocols.md)) already covers that case: a record conforms to
`protocol Named: name: string` when it has a `name: string` field, and the
compiler builds a witness for it.

A named protocol still needs a declaration for every field set a function
reads. Row types are anonymous field-only protocols written inline in a type
annotation. A function states which fields it needs and accepts any record
that has them, without a separate protocol declaration.

## Syntax

A row type is written in braces. It is a type annotation, not a value
constructor, and it does not replace record declarations or record literals.

```sigil
record Person:
    name: string
    age: int32

fn greet(person: { name: string, ... }) -> string:
    return `Hello {person.name}`

fn main() -> None:
    print(greet(Person { name: 'Ana', age: 30 }))
```

The row forms are:

```text
{ field: Type, ... }       open row: requires the fields and permits extras
{ field: Type }            closed row: requires exactly these fields
{ field: Type, ...R }      open row whose tail is the type parameter R: row
```

Rules:

- A row lists at least one field. `{}` and `{ ... }` are rejected.
- Fields may end with a trailing comma, including after `...` or `...R`.
- Labels must be unique. The `...` or `...R` tail must be the last item.
- A row may be an explicit type argument: `first[{ name: string, ... }](user)`.
- A `{` in a type position starts a row. An effect clause always starts with
  `& {`, so `-> { name: string, ... } & {IO}` is unambiguous: a row field is a
  `label: Type` pair, an effect clause lists effect names.

`row` is a contextual kind keyword. It means "row tail" only as the bound of a
type parameter, as in `[R: row]`. Elsewhere `row` is an ordinary identifier.

### Allowed positions

Rows are valid in the type annotations of parameters, returns, locals,
collection elements (`list`, `set`, map values, `array`), `Option`, tuple
elements and `Callable` parameters and results. A row is not valid as a record,
class or protocol field type, as a `Union` member (written or inferred), as a
class or protocol base, or as the target of a type test.

### Row tails

`[R: row]` declares a row tail parameter. `{ name: string, ...R }` behaves as
a type parameter `R` bounded by the open row `{ name: string, ... }`. The
caller's record type binds `R`, so a function can return the caller's exact
record type:

```sigil
record User:
    name: string
    email: string

fn keep_name[R: row](value: { name: string, ...R }) -> { name: string, ...R }:
    print(value.name)
    return value

fn main() -> None:
    let user: User = keep_name(User { name: 'Ana', email: 'ana@example.com' })
    print(user.email)
```

Every use of `...R` in one signature must list the same fields. A row tail
parameter must appear as a tail at least once. Inside the function, `R` is the
bounded type parameter.

### Callable rows

A callable type with a row parameter matches only callables with the same row
type. Callable compatibility stays invariant, as for every other `Callable`.

```sigil
fn display(value: { name: string, ... }) -> string:
    return value.name

fn main() -> None:
    let render: Callable[{ name: string, ... }, string] = display
    print(render(Person { name: 'Ana', age: 30 }))
```

## Semantics

### Lowering

An open row is an anonymous field-only protocol. The analyzer names it by its
canonical text (fields sorted by label), so two annotations with the same
fields in any order are the same type. Passing a record to a row reuses
protocol conformance and the record protocol witness: the record is boxed and
read through the witness. No separate runtime representation exists.

A closed row is the same protocol plus an exact-field check: the record must
declare exactly the listed fields.

A row tail is a bounded generic: `R` is a type parameter bounded by the open
row, and generic specialization gives one copy of the function per record
type.

### Sources

Only records satisfy rows. A record satisfies an open row when it declares every
listed field with the same type, and a closed row when it also declares no other
field. Defaulted record fields count as declared fields. Generic records
satisfy rows through their specialized field types.

Classes, unions, protocol values, tuples and maps do not satisfy rows, even
when they expose matching members. A value of one row type does not convert to
a different row type; pass the record itself or use a row tail.

### Field access

A row value exposes only its listed fields. Fields are read-only: assigning
through a row is rejected, as records are immutable. A collection held in a
row field is constant too, so `value.tags.append('x')` is rejected as it is on
a record field. Reading a field the row
does not list is an error, even when the underlying record has it.

### Equality and hashing

`==` and `!=` work on two values of the same row type. They are equal only
when both hold the same nominal record type and that record's `==` holds for
the two records. Values of different record types are never equal. Hashing
follows the same rule, so row values work in sets and as map keys when the
records are hashable. Floating-point fields follow IEEE comparison, as record
`==` does.

The same rule applies to every protocol value that holds a record. A protocol
value that holds a class compares like class `==`.

Membership follows the same rule in every form. `value in items` and
`items.contains(value)` accept a row or protocol value of the element type,
or a record (or, for protocols, a class) that converts to it. The needle is
converted as an assignment would convert it, so it must conform.

This changes protocol values that hold records. Before, `==` on them failed to
compile, and sets, map keys and `in` compared the boxes by identity. Now they
compare record content, so a set of protocol values keeps one copy of equal
records.

### Type tests

A type test on a row value (`value is Person`, or a `Person` type pattern in
`match`) is rejected in v1. The row hides its record type on purpose; use a
row tail to keep the caller's type.

## Diagnostics

| Code | Meaning |
|---|---|
| `E0301` | Row type mismatch: the value is not a record (class, union, protocol or other row value) |
| `E0302` | A record lacks a field the row requires |
| `E0303` | A record field has a different type from the row field |
| `E0308` | A field read on a row value names a field the row does not list |
| `E0310` | A record has a field that a closed row does not list |
| `E0311` | Invalid row type: duplicate label, or a field type that uses a type parameter |
| `E0312` | Row type in an unsupported position (record, class or protocol field, or `Union` member) |
| `E0313` | Type test on a row value |
| `E0314` | Invalid row tail: `R` is not a `row` parameter, is unused as a tail, or its uses list different fields |

`{}`, `{ ... }` and a tail that is not last are parse errors.

## Edge cases

- Field order in a row annotation does not matter.
- A row tail parameter is not valid on classes, records or protocols.
- A generic function can take a row parameter, but a row field type cannot
  name a type parameter in v1.
- Rows do not cross the C boundary. [SEP-038](038-ffi.md) owns the C ABI, and
  rows are not valid in C signatures in v1. A Sigil `export` is the module
  export of [SEP-013](013-modules.md); it may export functions with row types.

## Alternatives considered

- Erased row handles with runtime descriptors and per-function specialization
  budgets: rejected. Protocol witnesses already give a working representation,
  and a second runtime model would duplicate it.
- A public C ABI for rows: rejected for v1. [SEP-038](038-ffi.md) defines the C
  boundary for scalars and pointers only.
- True row extension, where `R` holds only the remaining fields: rejected for
  v1. Binding `R` to the whole record covers the use case of returning the
  caller's type, and it reuses generic specialization.
- Structural compatibility for classes, tuples and maps: rejected because it
  overlaps with protocols and makes field ownership ambiguous.
- Canonical NaN and signed-zero equality for rows: rejected. Rows compare like
  the records they hold.

## Resolved questions

Resolved on 2026-12-18:

- Representation: an anonymous field-only protocol, not an erased handle.
- C ABI: none in v1.
- Sources: records only.
- Equality: same nominal record and that record's `==`.
- Union sources and type tests on row values: rejected in v1.
- Row-typed record fields: deferred.

## Status

Implemented. The parser, analyzer and native code generator support open and
closed rows, row tails, rows in every allowed type position, row equality and
hashing, and rows across modules. The runnable example is
[`16c-row-types.sl`](../examples/03-advanced/16c-row-types.sl), and the user
guide page is [Row types](../lang/03-advanced/07-row-types.md).

## See also

- [Records](016-records.md)
- [Protocols](017-protocols.md)
- [Modules](013-modules.md)
- [Generics](021-generics.md)
- [Structured diagnostics](034-structured-diagnostics.md)
- [Foreign Function Interface](038-ffi.md)
- [Union type patterns](043-union-type-patterns.md)
- [Language guide](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Recorded records as the foundation for row polymorphism and linked protocols and the
  FFI.

### Update — 2026-12-30

- Renamed the section of settled questions.
