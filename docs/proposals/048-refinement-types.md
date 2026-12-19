---
sep: 048
status: proposed
proposed: 2026-12-19
approved:
implemented:
superseded-by:
---

# Refinement Types

> **Status:** proposed. Design only; nothing is implemented. All syntax on
> this page is proposed. Builds on [SEP-046](046-pure-functions.md) and
> [SEP-047](047-design-by-contract.md).

## Motivation

Many values have a type that is too wide. A port is an integer from 1 to
65535; a percentage is a float from 0 to 100; a username is a non-empty
string. Today a function that needs a port takes `int32` and either checks
the range in every function or trusts every caller. Contracts
([SEP-047](047-design-by-contract.md)) move the check to the declaration, but
the fact is lost when the value is passed on: each function that receives it
must state `requires 1 <= port <= 65535` again.

A refinement type names the fact once, attaches it to the value, and checks
it only where a value enters the type:

```sigil
type Port = int32 where 1 <= value <= 65535

fn connect(host: string, port: Port) -> None:
    ...                              # port is known to be in range here
```

Refinement types are complete with runtime checks at the entry points. The
optional verification track ([SEP-055](055-static-verification.md)) makes
them verified subtypes: it can prove that an arithmetic result stays in the
refinement, so the check disappears.

## Current state

Sigil has no `type Name = ...` declaration. `type` is already a lexer
keyword, but the parser accepts it only inside a protocol, as an associated
type (`type Item`, [SEP-021](021-generics.md)); a top-level `type` line is a
parse error today. There is also no `uint16`; the primitive integers are
`byte`, `int8`, `int32`, and `int64` ([SEP-003](003-primitive-types.md)).
This SEP therefore introduces the declaration, and its examples use `int32`
with an explicit range where the design note used `uint16`.

## Syntax

```sigil
type Port = int32 where 1 <= value <= 65535
type Positive = int64 where value > 0
type Percent = float64 where 0.0 <= value <= 100.0
type Username = string where 0 < len(value) <= 32
type Ordered = Span where value.low <= value.high
```

A refinement declaration is module-level. `value` is a contextual name inside
the `where` predicate only; it is the value being tested. Everywhere else
`value` stays an ordinary identifier (the examples corpus uses it widely).
`where` is a contextual keyword after the base type of a `type` declaration.

`export type` exports the refinement like any declaration
([SEP-013](013-modules.md)).

```ebnf
type_declaration = "type", identifier, equal, type, "where", expression, newline;
```

Each refinement `R` has two compiler-provided conversions:

```sigil
let checked: Result[Port, RefinementError] = Port.from(number)
let port: Port = try Port.from(number)     # composes with try (SEP-018)
let trusted: Port = Port(number)           # traps when the predicate fails
```

`RefinementError` is a compiler-owned record, like `PipelineError`
([SEP-018](018-result-and-try.md)):

```sigil
record RefinementError:
    type_name: string
    message: string
```

## Semantics

### Subtyping

A refinement `R` of base `B` is a nominal subtype of `B`:

- `R` converts to `B` implicitly and keeps the value. A `Port` can be passed
  wherever an `int32` is expected.
- `B` converts to `R` only through an entry point: a literal that the
  compiler checks, `R.from(x)`, or `R(x)`.
- Two refinements are distinct types even with the same predicate. `Port`
  does not convert to another refinement of `int32` without an entry point.
- Collections are invariant, as today ([SEP-021](021-generics.md)):
  `list[Port]` is not a `list[int32]`, and no conversion copies it.

The runtime representation of `R` is the representation of `B`. No tag and
no wrapper exist at runtime.

### Entry points

1. **Literals and constant expressions.** When the expected type is `R`, the
   literal adopts the base type as today ([SEP-003](003-primitive-types.md)),
   then the analyzer evaluates the predicate. A predicate that the constant
   folder decides to `false` is a compile error:

   ```text
   error: 70000 is not a valid Port: requires 1 <= value <= 65535
   ```

   When the predicate calls a function, the constant folder cannot decide it.
   Until [SEP-051](051-compile-time-execution.md) exists, such a literal
   becomes a checked conversion at runtime, with the same trap as `R(x)`.
   With SEP-051, the analyzer evaluates the predicate at compile time.

2. **`R.from(x)`** returns `Ok(x)` when the predicate holds, else
   `Err(RefinementError)`.

3. **`R(x)`** returns `x` when the predicate holds and traps otherwise, the
   same way `byte(x)` traps on a value out of range
   ([SEP-003](003-primitive-types.md)). The message names the type and the
   predicate, as a contract violation does in SEP-047.

The predicate must be pure (SEP-046) and its type `bool`.

### Operations

Every operation on `R` is the operation on `B`. Its result has type `B`, not
`R`:

```sigil
let a: Port = 8080
let b: int32 = a + 1            # int32
let c: Port = Port(a + 1)       # checked entry
```

Without SEP-055 this is the whole rule: arithmetic never preserves a
refinement implicitly, because `8080 + 60000` leaves the range. With SEP-055,
an assignment `let c: Port = a + 1` is accepted when the solver proves the
predicate for `a + 1` from the facts known at that point (for example, a
preceding `if a < 65535:`); otherwise it is an error that suggests `Port(...)`
or `Port.from(...)`.

### Where refinements may be based

v1 allows bases whose values cannot change after the check:

- scalars (`byte`, `char`, `int8`, `int32`, `int64`, `float32`, `float64`,
  `bool`);
- `string`;
- records, which are deep-frozen at construction ([SEP-016](016-records.md));
- tuples of the above;
- another refinement (`type SmallPort = Port where value < 1024`), whose
  predicate is the conjunction of both.

Mutable collections and classes are rejected as bases. `type Sorted =
list[int32] where ...` would be broken by the next `append` through any
alias. Rules for preserving a predicate under mutation belong to a later SEP.

`Option[R]`, `list[R]`, `map[K, R]`, record fields of type `R`, and union
members of type `R` are allowed: each element entered the type through an
entry point.

### Generics and protocols

`R` is a type argument like any other. A generic function specialized at `R`
sees a value of type `R`. Builtins and methods that accept the base, such as
`len(value)` on a refined string, accept `R` and return base types. Protocol
conformance follows the base.

### Relation to record invariants

`invariant` (SEP-047) restricts every value of one record declaration.
A refinement restricts a subset of an existing type and leaves the base type
open. Both use the same check and message machinery; an invariant is the
right tool when no unrestricted value of the record should ever exist.

### Property-based tests

A refinement is generated by generating the base and keeping values that
satisfy the predicate, or by an explicit generator. See
[SEP-054](054-property-based-testing.md); refinement generators are a later
step there.

## Dependencies

- [SEP-046](046-pure-functions.md): purity of predicates. Required.
- [SEP-047](047-design-by-contract.md): check, trap, and message machinery.
  Required.
- [SEP-018](018-result-and-try.md): `Result` and `try` for `R.from`.
- [SEP-051](051-compile-time-execution.md): compile-time evaluation of
  predicates that call functions. Optional; runtime checks cover the gap.

Optional: [SEP-055](055-static-verification.md). Runtime-checked
refinements are a complete end state. SEP-055 turns each entry point and
each use into an obligation, proves arithmetic results stay in the type, and
removes checks it proves. Neither the solver nor termination checking is a
prerequisite of this SEP.

## Phasing

1. **MVP:** `type R = B where p` for scalar and string bases, implicit
   widening to the base, `R.from`, `R(x)`, `RefinementError`, constant-folded
   literal checks.
2. Record and tuple bases; refinements of refinements.
3. Compile-time predicate evaluation through SEP-051.
4. With SEP-055: proven entries without an explicit conversion.

## Alternatives considered

- **Wrapper records** (`record Port: value: int32` with an `invariant`).
  Works today with SEP-047 alone, but every use needs `.value`, and there is
  no zero-cost conversion to `int32`. Kept as the user-level fallback.
- **Plain type aliases first** (`type Port = int32`). Useful, but they add a
  name without adding a guarantee. Left as an open question so this SEP stays
  focused.
- **Preserving refinements through arithmetic by default** (with runtime
  checks on every operation). Rejected: silent checks on ordinary `+` hide
  costs and traps; the conversion should be visible, or proven by SEP-055.
- **Refinements on parameters only** (`fn f(port: int32 where ...)`).
  Rejected: the fact is lost when the value is passed on, which is the
  problem this SEP solves.

## Open questions

- Should `type Name = T` without `where` be a transparent alias in the same
  change?
- Naming: `R.from(x)` and `R(x)`, or `R.try_from(x)` and `R.unchecked(x)`?
  `R(x)` trapping matches the casts of SEP-003.
- Is `value` the right contextual name, or should the declaration name it
  (`type Port = p: int32 where 1 <= p <= 65535`)?
- Does a refinement of a float need special rules for NaN, which fails every
  comparison?
- Diagnostic codes for statically rejected literals.

## Status

Proposed. No compiler stage implements refinement declarations.

## See also

- [Pure Functions](046-pure-functions.md)
- [Design by Contract](047-design-by-contract.md)
- [Static Verification](055-static-verification.md)
- [Primitive Types](003-primitive-types.md)
- [Result and Try](018-result-and-try.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
