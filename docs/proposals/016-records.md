---
sep: 016
status: implemented
proposed: 2026-09-11
approved: 2026-09-18
implemented: 2026-09-18
superseded-by:
categories: [type-system]
depends-on: []
related: [030, 049]
---
# Records

> **Status:** implemented

**Guide:** [Records](../lang/03-advanced/01-records.md). **Example:** [`15-records.sl`](../examples/03-advanced/15-records.sl).

## Overview

Records describe nominal immutable values with named fields. A field may have a type,
an initializer, or both. The intended value model is immutable, with no
methods or inheritance, and value-based comparison.

## Syntax

The grammar form is a declaration followed by an indented field block:

```sigil
record Person:
  name: string
  age: int8 = 0
  active: bool = true
```

The grammar also reserves `struct` with the same block shape and supports
generic record declarations such as `record Box[T]:`.

## Semantics

Fields without defaults are required. Supplied fields are evaluated in the order
in which they are written; defaults of omitted fields follow, in declaration
order. Construction is named-only, and generic arguments can be inferred from
field values or an expected record type. Records do not inherit from classes or
implement methods in their body. A record can satisfy a field-only protocol,
including generic field requirements, when used as a protocol value. Equality
compares corresponding fields in declaration order. `<` needs
[`@derive(Comparable)`](058-core-protocols.md#deriving), which uses the same order. `+`,
`-`, and the prefix `-` need `Addable`, `Subtractable`, and `Negatable` in it.

**Effect typing ([SEP-022](022-effects.md)):** an omitted
field's default contributes its effects to record construction. An explicitly
supplied field skips that default, including inferred `Blocking`. Constructing
a record with a blocking omitted default is invalid in async code. A default can use
a field that is declared later, in its own record or in another one, when that field
has a written type. A default that builds its own record without the field, directly or
through the defaults of other records and variants, never ends and is the error `E0379`.
The native compiler also follows the functions that a default calls, and reports the
error when they always build that record without the field. A build that only a
branch reaches is accepted, and method calls and function values are not followed.

A field with a default can have no written type, and then has the type of the
default, which can be any expression that a written field accepts: literals,
calls, constants, record and variant literals, and operations on them. The
default sees the functions, records and enums of the module and its imports, and
the module constants and variables declared above the record. The type must be
one that a field can store.

Records accept primitives, strings, records, tuples, options, arrays,
results, collections, and [persistent
collections](053-persistent-collections.md#in-records-and-tuples) when all nested values
are record-storable. Union
fields support boolean, byte, character, numeric, string, list, set, map,
record, tuple, option, and persistent collection members, subject to the same nested storage rules.
Union fields with `Result` members are unsupported. Classes, protocol values,
functions, closures, and recursive record values are rejected. A generic body that
stores a `T` in a record or a variant is checked again for each call, so a call that
gives `T` a class is `E0381`, as a tuple is
([SEP-009](009-collections.md)). Record
construction deep-copies and freezes supported nested values, including the
active member of a union, as shown in
[`15e-union-members.sl`](../examples/03-advanced/15e-union-members.sl). A persistent
collection whose elements cannot change is shared instead of copied. See
[SEP-033](033-surface-ergonomics.md) for the narrower synchronous effect coverage.

Row types ([SEP-030](030-row-polymorphism.md)) let a function accept any
record with the listed fields. For example:

```sigil
fn greet(person: { name: string, age: int8, ... }) -> string:
    return `Hello {person.name}`
```

Only records satisfy rows. A row value reads the record through its protocol
witness, so the record stays immutable.

## Status

The parser, analyzer, and native code generator support records, defaults,
generic specialization, field access, field-only protocol witnesses,
immutability, and structural equality. A record protocol witness reads boxed
fields; writes trap because records are immutable. A method that changes a collection
does not compile on a record field, and traps when called through an alias of the
field. Records are hashable only when every field is hashable. Union fields
store record, tuple, and option members by value. A record declares no methods,
but the compiler gives it those of the core protocols, such as `equals` and
`hash`, so it can be a value of `Equatable` or `Hashable`
([SEP-058](058-core-protocols.md#what-each-type-has)). Methods in record bodies,
witnesses for them, inheritance, and recursive layouts remain deferred.

## Edge cases

- A field initializer does not make the field untyped; its declared type still
  controls the field value.
- Empty records are not represented by a special grammar production; a record
  block still requires declaration layout.
- A record holds its fields inline, but a field with more than 16 parts, such as
  a record of several records, is a pointer to a counted cell that never changes.
  Copies of the record and spreads share the cell, so three fields of the next
  record at each of n levels cost n types and not 3^n parts. Only the layout
  differs: reads, equality, hashes, and text are those of an inline field. A new
  value of such a field allocates its cell. A field whose type contains
  `complex` is always inline, and so are the fields of `@repr(C)` records.
- `record`, `struct`, and `union` are distinct declaration forms in the grammar.

## See also

- [Classes](012-classes.md)
- [Collections](009-collections.md)
- [Primitive types](003-primitive-types.md)
- [Generic records as protocol values](../examples/03-advanced/15b-generic-records-as-protocol-values.sl)
- [Hashable record keys](../examples/03-advanced/15c-hashable-record-keys.sl)
- [Record collection immutability](../examples/03-advanced/15d-record-collection-immutability.sl)

## Revision history

### Update — 2026-12-28

- Added links to row polymorphism and sum types to distinguish those designs from
  basic records.

### Update — 2026-12-30

- Distinguished declared record methods from the generated core witnesses of SEP-058.

### Update — 2027-01-01

- Stated how a field without a written type takes the type of its default. The
  Python compiler did this already. The native compiler only did it for literals
  and now accepts any default ([#813](https://git.rdenadai.dev/rdenadai/sigil/issues/813)).
- The native compiler now reports `E0379` for a default that builds itself
  through functions, which compiled and recursed without an end
  ([#813](https://git.rdenadai.dev/rdenadai/sigil/issues/813)). Compatibility:
  such a program no longer compiles.
