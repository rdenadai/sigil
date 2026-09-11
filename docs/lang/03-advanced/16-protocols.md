# Protocols

> **Status:** reserved

## Overview

Protocols define structural behavior requirements. `Self` names the concrete
receiver type in a protocol method signature. A future checker can use a
protocol as a bound without requiring nominal inheritance.

## Syntax

The grammar accepts a protocol name, optional type parameters, and an indented
member block. Members may be method signatures, associated types, or typed
fields.

```sigil
protocol Comparable:
  fn compare(self, other: Self) -> int32
```

Associated types and fields use these grammar forms:

```sigil
protocol Container[T]:
  type Item
  length: int32
  fn get(self, index: int32) -> T
```

## Semantics

Implementations are expected to satisfy every required member. Method
signatures contain no body. `Self` is resolved per implementing receiver, not
as a globally fixed type. Dispatch, bounds, and associated-type equality are
type-system concerns rather than parser concerns.

## Status

Protocol dispatch, bounds, associated types, and parser support are not yet
implemented. The grammar records declaration shape, but current parsing
rejects protocol declarations.

## Edge cases

- A protocol method uses `self` as its receiver name; ordinary identifiers are
  also allowed by the method-parameter grammar.
- `Self` is a type name in signatures, not a call or member-access expression.
- A protocol member has a newline-terminated signature and no body.

## See also

- [Classes](../02-intermediate/11-classes.md)
- [Functions](../01-basics/07-functions.md)
- [Primitive types](../01-basics/03-primitive-types.md)
