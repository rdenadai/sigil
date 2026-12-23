---
sep: 017
status: implemented
proposed: 2026-09-11
approved: 2026-09-11
implemented: 2026-09-18
superseded-by:
---
# Protocols

> **Status:** implemented

**Guide:** [Protocols](../lang/03-advanced/02-protocols.md). **Example:** [`16-protocols.sl`](../examples/03-advanced/16-protocols.sl).

## Overview

Protocols define structural behavior requirements. `Self` names the concrete
receiver type in a protocol method signature. Conformance is checked at
protocol use sites when a class or field-compatible record is used as a
protocol value.

## Syntax

The grammar accepts a protocol name, optional type parameters, and an indented
member block. Members may be method signatures, associated types, or typed
fields.

```sigil
protocol Comparable:
  fn compare(self, other: Self) -> int32:
    ...
```

Associated types and fields use these grammar forms:

```sigil
protocol Container[T]:
  type Item
  value: Item
  fn get(self, index: int32) -> T:
    ...
```

The analyzer infers associated types from required fields and method signatures
when a class is used as a protocol value. Field-only protocols also accept
records.

```sigil
class ExplicitBox:
  # Conformance is inferred when value is passed to a Container parameter.
  value: int32 = 1

  fn get(self, index: int32) -> int32:
    return self.value

class InferredBox:
  # Conformance is inferred when value is passed to a Container parameter.
  value: int32 = 1

  fn get(self, index: int32) -> int32:
    return self.value
```

## Semantics

Implementations must satisfy every required field and method. Types inside a
required member match exactly: a member declared with a protocol type needs the
same protocol type in the implementation, not a class that conforms to it,
because the witness does not convert values. Method signatures
contain no body. `Self` is resolved per implementing receiver, not as a
globally fixed type. Records may conform only to protocols without methods;
their protocol fields are read-only and a dispatched write traps. Generic
declarations can use a protocol as a structural bound, for example
`fn use[T: Sized](value: T) -> None:` or
`class Holder[T: Sized]:`.

Protocol-typed values are dynamically dispatched through a fat value containing
the object and its witness table. Protocol methods and fields support dynamic
dispatch; class-backed fields support both reads and `:=` writes. Record-backed
fields support reads and trap on writes. Protocol values retain and release
their object through the ownership runtime. A `Self` argument crossing
an erased protocol boundary is checked against the receiver witness; a mismatch
traps rather than invoking an incompatible implementation.

Two values of the same protocol type compare with `==` and `!=`. Values that
hold records are equal only when both hold the same record type and that
record's `==` holds. Values that hold classes compare by identity, like class
`==`. A record value and a class value are never equal. Hashing follows the
same rule, so protocol values work in sets and as map keys. Sets, map keys and
`in` used to compare record boxes by identity; they now keep one copy of equal
records.

**Effect typing (SEP-022; synchronous partial, async pending SEP-023):** an
implementing method's effective effects must be a subset of those in the
protocol requirement, including inferred `Blocking`. A pure protocol method
cannot dispatch to an effectful witness. The compiler-owned `Stringable`
protocol is pure; a concrete class with an effectful `to_string()` cannot
conform to it, although concrete-value interpolation may call that method and
propagate its effects (SEP-005).

## Status

Protocol declarations, structural conformance, associated-type inference,
named associated-type bindings at protocol use sites, generic protocol bounds,
dynamic witness dispatch, field read/write dispatch, `Self`
identity checks, and protocol-value ownership are implemented. Bounds and
conformance are checked at declarations and uses, and bounded type parameters
provide protocol member lookup inside generic bodies. Declaration order does
not matter: functions, classes and other protocols can use a protocol declared
below them, and its conformance is checked there as well.

Custom iteration through a protocol is out of scope for v2. Range, collection,
and other existing `for` forms are unrelated to protocol conformance.

## Edge cases

- A protocol method uses `self` as its receiver name; ordinary identifiers are
  also allowed by the method-parameter grammar.
- `Self` is a type name in signatures, not a call or member-access expression.
- A protocol method may end at the newline or have a colon and a block
  containing only `...` or `pass`. Either form declares a requirement, not
  an executable body.
- Protocol conformance is implicit; `impl` and `implements` are rejected.
- A protocol is not a valid `Union` member, whether written
  (`Union[Display, int32]`) or inferred (`[display_value, 3]`), and also after
  generic substitution. The error is `E0300`. A union tags each member by its
  concrete type, and a protocol value hides that type. Boxing a protocol member
  was considered and rejected for now: it would need union conversion,
  equality, hashing, printing and type tests for protocol payloads, and
  `Union[Display, Box]` would make member selection ambiguous for a `Box`.

## See also

- [Classes](012-classes.md)
- [Functions](007-functions.md)
- [Primitive types](003-primitive-types.md)
- [Generic records as protocol values](../examples/03-advanced/15b-generic-records-as-protocol-values.sl)
- [Generic protocol specializations](../examples/03-advanced/16b-generic-protocol-specializations.sl)
