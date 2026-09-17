# Protocols

> **Status:** implemented in v2

## Overview

Protocols define structural behavior requirements. `Self` names the concrete
receiver type in a protocol method signature. Classes opt into named protocol
implementations with a class-body `implements` declaration; structural
conformance is also checked when a class is used as a protocol value.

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
  value: Item
  fn get(self, index: int32) -> T
```

Classes may bind associated types explicitly, or let the analyzer infer a
binding from required fields and method signatures:

```sigil
class ExplicitBox:
  implements Container[int32, Item=int32]
  value: int32 = 1

  fn get(self, index: int32) -> int32:
    return self.value

class InferredBox:
  implements Container[int32]
  value: int32 = 1

  fn get(self, index: int32) -> int32:
    return self.value
```

## Semantics

Implementations must satisfy every required field and method. Method signatures
contain no body. `Self` is resolved per implementing receiver, not as a
globally fixed type. Generic declarations can use a protocol as a structural
bound, for example `fn use[T: Sized](value: T) -> None:` or
`class Holder[T: Sized]:`.

Protocol-typed values are dynamically dispatched through a fat value containing
the object and its witness table. Protocol methods and fields support dynamic
dispatch; fields support both reads and `:=` writes. Protocol values retain and
release their object through the ownership runtime. A `Self` argument crossing
an erased protocol boundary is checked against the receiver witness; a mismatch
traps rather than invoking an incompatible implementation.

## Status

Protocol declarations, class-body implementations, structural conformance,
associated-type inference, explicit named associated-type bindings, generic
protocol bounds, dynamic witness dispatch, field read/write dispatch, `Self`
identity checks, and protocol-value ownership are implemented. Bounds and
conformance are checked at declarations and uses, and bounded type parameters
provide protocol member lookup inside generic bodies.

Custom iteration through a protocol is out of scope for v2. Range, collection,
and other existing `for` forms are unrelated to protocol conformance.

## Edge cases

- A protocol method uses `self` as its receiver name; ordinary identifiers are
  also allowed by the method-parameter grammar.
- `Self` is a type name in signatures, not a call or member-access expression.
- A protocol member has a newline-terminated signature and no body.
- `implements` is a class-body declaration, not a protocol base class.

## See also

- [Classes](../02-intermediate/11-classes.md)
- [Functions](../01-basics/07-functions.md)
- [Primitive types](../01-basics/03-primitive-types.md)
