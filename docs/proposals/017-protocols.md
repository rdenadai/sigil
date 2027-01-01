---
sep: 017
status: implemented
proposed: 2026-09-11
approved: 2026-09-11
implemented: 2026-09-18
superseded-by:
categories: [type-system]
depends-on: [007]
related: [012, 021, 058]
---
# Protocols

> **Status:** implemented

**Guide:** [Protocols](../lang/03-advanced/02-protocols.md). **Example:** [`16-protocols.sl`](../examples/03-advanced/16-protocols.sl).

## Overview

Protocols define structural behavior requirements. `Self` names the concrete
receiver type in a protocol method signature. Conformance is checked at
protocol use sites when a class or field-compatible record is used as a
protocol value. A record also has the `to_string` that the compiler gives it, and
in a bound the built-in types have `to_string` and `len`
([SEP-058](058-core-protocols.md#what-each-type-has)).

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

### Protocols that extend others

A protocol names the protocols that it extends in parentheses, with their type
arguments. It then requires the members of all of them, and of their parents:

```sigil
protocol Named:
    fn name(self) -> string

protocol Source[T]:
    fn get(self) -> T

protocol Entry[T](Named, Source[T]):
    fn stock(self) -> int32

protocol Item(Named, Source[string]):
    pass
```

A body of only `pass` or `...` declares no member of its own. There,
`Item` accepts every type that has `name` and `get`.

A value of a protocol is accepted where one of its parents is expected. The
object stays the same; only the table of its methods changes. This holds inside
`Option`, `Result`, tuples, and collections as well. As for every other
conversion of an element type, a converted collection is a new one with the same
objects.

Nothing converts in the other direction, and a value that passed through
`Named` does not become an `Item` again.

### Static requirements

A protocol can require a `static` method. A bounded type parameter calls it on
the type:

```sigil
protocol Default:
    static fn default() -> Self

fn or_default[T: Default](value: Option[T]) -> T:
    return value ?? T.default()
```

A class satisfies it with a `static fn` of the same signature, its own or
inherited. A method with `self` does not satisfy it, nor the other way round.

A protocol with a static member, declared or inherited, is only a bound. As the
type of a value, field, parameter, or element it is an error (`E0386`), because a
value does not carry the type that the method is called on.

## Semantics

Implementations must satisfy every required field and method. Types inside a
required member match exactly: a member declared with a protocol type needs the
same protocol type in the implementation, not a class that conforms to it,
because the witness does not convert values. Method signatures
contain no body. `Self` is resolved per implementing receiver, not as a
globally fixed type. Records declare no methods, so they conform only to protocols without
methods, or with the methods that the compiler gives them
([SEP-058](058-core-protocols.md#what-each-type-has));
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
record's `==` holds. Values that hold classes compare like class
`==`: by identity, or with `equals` ([SEP-058](058-core-protocols.md#rules-for-a-class)). A record value and a class value are never equal. Hashing follows the
same rule, so protocol values work in sets and as map keys. Sets, map keys and
`in` used to compare record boxes by identity; they now keep one copy of equal
records.

### Type tests

A protocol value hides the type of what it holds. `is`, `is not`, and the type and record
patterns of `match` find it again:

```sigil
if shape is Circle:              # shape is a Circle in this block
    print(shape.radius)
match shape:
    Square { side } => print(side)
    other: Circle => print(other.radius)
    _ => print('unknown')
```

- The type is a record or a class that conforms to the protocol, otherwise the test is an
  error (`E0322`): it could never be true. A generic type is written with its arguments:
  `value is Box[int32]`.
- An object also has the type of each base class of its class.
- A `match` needs an arm for every other type, such as `_`: a program can always add one more.
- After `if value is not Circle: return ...`, the value is a `Circle`. When a test is false,
  the type stays that of the protocol.
- A test for another protocol is an error. A value of a type parameter is tested only after
  a conversion: `let value: Shape = item`.
- `Option[Shape]` has the members `Shape` and `None`; test for `None` first.

**Effect typing ([SEP-022](022-effects.md)):** an
implementing method's effective effects must be a subset of those in the
protocol requirement, including inferred `Blocking`. A pure protocol method
cannot dispatch to an effectful witness. The core `Stringable`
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

A protocol can extend others, and require static methods
([SEP-058](058-core-protocols.md)). A type parameter can have several bounds
([SEP-021](021-generics.md#bounds)).

Custom iteration through a protocol was out of scope for v2. Since
[SEP-058](058-core-protocols.md#iteration), an object with `iter()` works with `for`. Range and
collection loops are unrelated to protocol conformance.

## Edge cases

- A protocol method uses `self` as its receiver name; ordinary identifiers are
  also allowed by the method-parameter grammar.
- `Self` is a type name in signatures. In the body of a class it also stands before a static member ([SEP-012](012-classes.md)).
- A protocol method may end at the newline or have a colon and a block
  containing only `...` or `pass`. Either form declares a requirement, not
  an executable body.
- A cycle of parents is an error at each protocol in it (`E0386`), and so is a
  parent named twice. A parent that is not a protocol is `E0372`.
- Two requirements of one name must be the same: the same field type, or the
  same signature with the same effects and `static`. Otherwise no type could have
  both, and the protocol is an error (`E0386`) at the member, or at the protocol
  when both come from parents. Repeating a requirement of a parent is allowed.
- A static requirement cannot perform user effects (`E0386`). The call through a
  type parameter has no value whose type would tell the effects apart.
- Two values compare with `==` only when their protocols are the same. Convert
  the child value to the parent first.
- Protocol conformance is implicit; `impl` and `implements` are rejected.
- A protocol is not a valid `Union` member, whether written
  (`Union[Display, int32]`) or inferred (`[display_value, 3]`), and also after
  generic substitution. The error is `E0300`. A union tags each member by its
  concrete type, and a protocol value hides that type. Boxing a protocol member
  was considered and rejected for now: it would need union conversion,
  equality, hashing, printing and type tests for protocol payloads, and
  `Union[Display, Box]` would make member selection ambiguous for a `Box`.
- A union becomes a protocol value where each of its members satisfies the
  protocol ([SEP-043](043-union-type-patterns.md#conversion)).

## See also

- [Classes](012-classes.md)
- [Functions](007-functions.md)
- [Primitive types](003-primitive-types.md)
- [Generic records as protocol values](../examples/03-advanced/15b-generic-records-as-protocol-values.sl)
- [Generic protocol specializations](../examples/03-advanced/16b-generic-protocol-specializations.sl)

## Revision history

### Update — 2026-12-28

- Recorded the function dependency for protocol members and connected the core
  protocol catalog.

### Update — 2026-12-30

- Updated the record conformance and iteration scope to match SEP-058.
