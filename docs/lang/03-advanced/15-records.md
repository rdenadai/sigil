# Records

> **Status:** reserved

## Overview

Records describe structural values with named fields. A field may have a type,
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

Fields without defaults are required by the intended constructor. Defaults are
evaluated when a field is omitted. Records do not inherit from classes or
implement methods in their body. Structural comparison uses corresponding
field names and values.

Open row types are a separate planned type notation. For example:

```sigil
fn greet(person: { name: string, age: int8, ... }) -> string:
  return `Hello {person.name}`
```

This notation is illustrative only: current `type` grammar does not include
row types or record construction expressions.

## Status

The vocabulary is reserved by the lexer; parser currently rejects record
declarations. Construction, defaults, comparison, and row types have no
implemented type-checker or runtime semantics.

## Edge cases

- A field initializer does not make the field untyped; its declared type still
  controls the field value.
- Empty records are not represented by a special grammar production; a record
  block still requires declaration layout supported by the future parser.
- `record`, `struct`, and `union` are distinct declaration forms in the grammar.

## See also

- [Classes](../02-intermediate/11-classes.md)
- [Collections](../02-intermediate/08-collections.md)
- [Primitive types](../01-basics/03-primitive-types.md)
