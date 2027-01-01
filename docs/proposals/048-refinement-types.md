---
sep: 048
status: implemented
proposed: 2026-12-19
approved: 2026-12-23
implemented: 2026-12-24
superseded-by:
categories: [type-system, verification]
depends-on: [046]
related: [047, 055]
---

# Refinement Types and Type Aliases

> **Status:** implemented, with checks at run time and for literals at compile time.
> Builds on [SEP-046](046-pure-functions.md) and [SEP-047](047-design-by-contract.md).

**Guide:** [Refinement types](../lang/04-expert/15-refinement-types.md), [Name a type](../lang/02-intermediate/07-match.md#name-a-type). **Example:** [`31-refinement-types.sl`](../examples/04-expert/31-refinement-types.sl), [`15i-type-aliases.sl`](../examples/03-advanced/15i-type-aliases.sl).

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

## Before this proposal

Sigil had no `type Name = ...` declaration. `type` was a lexer keyword that the parser
accepted only inside a protocol, as an associated type (`type Item`,
[SEP-021](021-generics.md)).

This proposal adds no primitive type. A refinement narrows an existing one, such as
`int32` with a range, and keeps its size, layout, and arithmetic
([SEP-003](003-primitive-types.md)).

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
The predicate is one expression, without a message after it: the name of the type
already says what the value should be. The declaration takes no type parameters. Without
`where` it declares a [type alias](#type-aliases).

`export type` exports the refinement like any declaration
([SEP-013](013-modules.md)).

```ebnf
type_declaration = "type", identifier, equal, type, [ "where", expression ], newline;
                 (* at module level, also after "export" *)
```

Each refinement `R` has two compiler-provided conversions:

```sigil
let checked: Result[Port, RefinementError] = Port.from(number)
let port: Port = try Port.from(number)     # composes with try (SEP-018)
let trusted: Port = Port(number)           # traps when the predicate fails
```

`RefinementError` is a record of the module `std.language.refinement`. A file that declares a
refinement or names `RefinementError` imports it without writing so:

```sigil
record RefinementError:
    type_name: string
    message: string
```

## Type aliases

```sigil
type Fields = Union[MultiMap[string, string], map[string, string]]

export fn get(url: string, headers: Fields = {}) -> Response:
    ...
```

`type Name = T` gives a type a second name. `Fields` and the union are the same type in every
place, also in `is`, in a type pattern, and as a type argument. It is not a new type, unlike a
refinement, an enum, or a record. So nothing converts, and the program that runs has no trace
of it.

- The type can be any type that a variable can have, and a protocol, as a bound. It can name
  types that are declared later in the file, and other aliases.
- The names in the type belong to the module that declares the alias. `export type` exports the
  alias like any declaration, and a module that imports it needs none of those names.
- An alias stands where its type can stand before a call, a field list, or a static member:
  `Table()` for `type Table = SortedMap[string, int32]`, `Pair { a: 1, b: 2 }`,
  `Size.parse(text)`, `Form.Circle`, and `class Special(Table)`. A union has no such places.
- An alias has no type parameters, and it cannot name itself. Both are error `E0400`. A
  declaration inside a function is `E0400` too. A generic type without its arguments,
  `type Boxes = Box`, is `E0372`, as in any other place.
- A message about a union writes the alias, and says once what it is. Of the types that
  a program writes, only a union always comes from an annotation. A `list[string]` can be the type
  of a literal, so it keeps its own name:

  ```text
  error[E0307]: Argument 1 expects stats.Numbers, got string
     = note: Parameter 'values' is declared as stats.Numbers. stats.Numbers is Union[...]
  ```

- An alias that nothing uses is the finding `unused-alias` of the linter
  ([SEP-036](036-linter.md)), unless it is exported.

`std.network.http` exports `Fields`, and `std.numbers.stats`, `std.numbers.series`, and `std.numbers.cluster` export `Numbers`.

## Semantics of refinements

The rule behind everything below: **a value whose type is a refinement satisfies its
predicate, always.** So no operation, conversion, or alias makes such a value without the
check, and no base has values that change after it.

### Subtyping

A refinement `R` of base `B` is a nominal subtype of `B`:

- `R` converts to `B` implicitly and keeps the value. A `Port` can be passed
  wherever an `int32` is expected.
- `B` converts to `R` only through an entry point: a literal that the
  compiler checks, `R.from(x)`, or `R(x)`.
- Two refinements are distinct types even with the same predicate. `Port`
  does not convert to another refinement of `int32` without an entry point.
- Collections are invariant: `list[Port]` is not a `list[int32]`, since an `append` through
  the second name could add a 0. No conversion copies it. A spread does:
  `let numbers: list[int32] = [...ports]`. The elements of a new literal enter the declared
  element type one by one, so an `Option[Port]` may stand in a `list[Option[int32]]`.
- Types whose values cannot change follow their parts: `Option[Port]`, `Result[Port, E]`,
  `tuple[Port, string]`, `Iterator[Port]`, and a record `Box[Port]` convert to the same
  type with `int32`.
- An enum does not: `Tree[Port]` is not a `Tree[int32]` (`E0307`). Its type argument says
  more than the types of its parts. A variant can build one type only
  ([SEP-050](050-gadts.md)), so a `match` on an `E[int32]` has no arm for a variant that
  builds an `E[Port]`, and no value may reach it.
- `Callable` types convert only when parameters and results are the same types.

The runtime representation of `R` is the representation of `B`. No tag and
no wrapper exist at runtime: after the analysis, the compiler replaces `R` with `B` in
every type.

### Entry points

1. **Literals and constant expressions.** When the expected type is `R`, the
   literal adopts the base type as today ([SEP-003](003-primitive-types.md)),
   then the analyzer evaluates the predicate, with the constant folder of SEP-047. This applies wherever a value enters `R`: a variable, an
   assignment, an argument, a default, a field, a `return`, a `yield`, a `resume`, an
   element of a collection literal, and each arm of `?:`, `match`, and `??`. A predicate
   that is `false` is a compile error:

   ```text
   error[E0401]: 70000 is not a valid Port: requires 1 <= value <= 65535
   ```

   The folder also knows the constants of the module, and the imported ones. It decides
   `value in ['day', 'month']` and `value.len() == 1` too, so `--check` reports a wrong
   literal without an evaluation. It cannot decide any other predicate, such as one that
   calls a function or computes, and the compiler evaluates the predicate for the literal as
   [SEP-051](051-compile-time-execution.md) describes. A literal that satisfies it needs no
   check in the program. One whose evaluation fails, or takes too many steps,
   becomes a checked conversion at runtime, with the same trap as `R(x)`. So does each one
   where nothing can be evaluated: on Windows, and in a predicate that gives the name
   `value` to a parameter of its own.

   A tuple or record literal always needs `R(...)` or `R.from(...)`: the check is a call,
   and the program should show it.

2. **`R.from(x)`** returns `Ok(x)` when the predicate holds, else
   `Err(RefinementError)`.

3. **`R(x)`** returns `x` when the predicate holds and traps otherwise, the
   same way `byte(x)` traps on a value out of range
   ([SEP-003](003-primitive-types.md)). The message names the type and the
   predicate, as a contract violation does in SEP-047:

   ```text
   contract violated: Port requires 1 <= value <= 65535
     --> net.sl:1:19
     value: main.sl:12:16
     blame: conversion
   ```

Both conversions take one value of type `B`. They work in a pipe (`number |> Port`) and
through a module (`net.Port(number)`). A value of `B` anywhere else is error `E0300`, whose
help names the two conversions.

The predicate must be pure (SEP-046) and its type `bool`. It only reads values: an
assignment in it is an error (`E0392`), as in a contract (SEP-047).

### Operations

Every operation on `R` is the operation on `B`. Its result has type `B`, not
`R`:

```sigil
let a: Port = 8080
let b: int32 = a + 1            # int32
let c: Port = Port(a + 1)       # checked entry
```

This includes `==`, `<`, `in`, hashing, and text: a `Port` equals the `int32` with its
value, `Port` keys and `int32` keys hash alike, and `print` shows the base value. A place of
type `R` takes no `+=`, `-=`, `++`, or `--`, because their result has type `B`.

A name, a field, an element, or a result of type `R` keeps it: `let p = port` declares a
`Port`. Where a type is built from values, it gets the base type, unless the place asks for
the refinement: `[port]` is a `list[int32]`, and `let ports: list[Port] = [port]` works. The same
holds for `any(port)` and a place of type `any[Port]`, and for a call `open(any(port, 80))`, which
checks each member for the parameter of type `Port`. `a ?? b`
has type `B`, since `b` need not satisfy the predicate, and fits a place of type `R` when `b`
does. The rest of a destructured tuple (`...rest`) has the base type too.

Without SEP-055 this is the whole rule: arithmetic never preserves a
refinement implicitly, because `8080 + 60000` leaves the range. With SEP-055,
an assignment `let c: Port = a + 1` is accepted when the solver proves the
predicate for `a + 1` from the facts known at that point (for example, a
preceding `if a < 65535:`); otherwise it is an error that suggests `Port(...)`
or `Port.from(...)`.

### Where refinements may be based

v1 allows bases whose values cannot change after the check:

- scalars (`byte`, `char`, `int8`, `int32`, `int64`, `float32`, `float64`,
  `bool`), but not `complex`, which has no order;
- `string`;
- records, which are deep-frozen at construction ([SEP-016](016-records.md));
- tuples of the above;
- another refinement (`type SmallPort = Port where value < 1024`), whose
  predicate is the conjunction of both. The conditions of the base run first, and the
  report names the type whose condition failed.

Everything else is error `E0400`. Mutable collections and classes are rejected as bases. `type Sorted =
list[int32] where ...` would be broken by the next `append` through any
alias. Rules for preserving a predicate under mutation belong to a later SEP. `Option`,
`Result`, `Union`, and enums are rejected too: put the refinement inside them.

NaN has no special rule. It fails every comparison, so a `float64` with a range excludes it.

`Option[R]`, `list[R]`, `map[K, R]`, record fields of type `R`, and union
members of type `R` are allowed: each element entered the type through an
entry point.

A union cannot hold `R` beside another member that converts to or from `B`, such as
`Union[Port, int32]` (`E0325`): both have the same values at run time, and the literal `80`
would fit both. In other unions, and in an `Option`, `is Port` and `port: Port =>` select the
member ([SEP-043](043-union-type-patterns.md)). They do not test the predicate of an
`int32`; that is what `Port.from` does.

C functions, callbacks, `@repr(C)` records ([SEP-038](038-ffi.md)), and `Matrix` elements
([SEP-059](059-numeric-matrices.md)) take the base type only: C can write any value, and a matrix operation
writes new elements. Shared memory holds plain numbers, which need a conversion like any other.
A refined value goes to a worker ([SEP-045](045-workers-and-isolates.md)) as a value of its base type does.

### Generics and protocols

`R` is a type argument like any other. A generic function specialized at `R`
sees a value of type `R`. Builtins and methods that accept the base, such as
`len(value)` on a refined string, accept `R` and return base types. Protocol
conformance follows the base. An override and a method of a protocol have exactly the types of
the declaration, as for other types: `fn open(self, port: int32)` does not override one that
takes a `Port`.

`T` is inferred as the base type unless the expected type, a written type argument, or another
argument such as a `list[Port]` asks for `Port`.

### Relation to record invariants

`invariant` (SEP-047) restricts every value of one record declaration.
A refinement restricts a subset of an existing type and leaves the base type
open. Both use the same check and message machinery; an invariant is the
right tool when no unrestricted value of the record should ever exist.

### Property-based tests

A parameter of a refinement type gets valid values only. The generator draws inside
the limits that it can read in the condition and refuses the values that break the
rest, or the test names a generator of its own. See
[SEP-054](054-property-based-testing.md#refinements-contracts-purity).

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

1. `type R = B where p` for scalar and string bases, implicit widening to the base,
   `R.from`, `R(x)`, `RefinementError`, constant-folded literal checks. Done.
2. Record and tuple bases; refinements of refinements. Done.
3. Compile-time predicate evaluation, with [SEP-051](051-compile-time-execution.md). Done.
4. Proven entries without an explicit conversion: part of
   [SEP-055](055-static-verification.md).

## Alternatives considered

- **Wrapper records** (`record Port: value: int32` with an `invariant`).
  Works today with SEP-047 alone, but every use needs `.value`, and there is
  no zero-cost conversion to `int32`. Kept as the user-level fallback.
- **Another keyword for aliases.** `type Port = int32` and `type Port = int32 where ...` read
  alike and differ in one word, but that word says what differs: the condition. Rejected.
- **Aliases with parameters** (`type Table[T] = map[string, T]`) and recursive aliases
  (`type Tree = Union[int32, list[Tree]]`). No type of the standard library needs the first, and
  an enum or a record says the second. Not in this SEP.
- **Preserving refinements through arithmetic by default** (with runtime
  checks on every operation). Rejected: silent checks on ordinary `+` hide
  costs and traps; the conversion should be visible, or proven by SEP-055.
- **Refinements on parameters only** (`fn f(port: int32 where ...)`).
  Rejected: the fact is lost when the value is passed on, which is the
  problem this SEP solves.

## Decisions

- `R.from(x)` and `R(x)` keep their names: `R(x)` stops the program like the casts of SEP-003.
- `value` keeps its name. In the predicate it hides a constant with that name.
- A literal that is not valid is `E0401`, the code of a constant that breaks a contract. A
  declaration that is not allowed is `E0400`, and a missing check is `E0300`.

## Implementation

A declaration becomes functions, as a contract does (`src/analyzer/refinements/`): one pure
function for the predicate, one behind `R(x)`, and one behind `R.from(x)`. Generics, imports,
and purity need no rule of their own. The type is a subclass of its base type, with its own
name. After the analysis, `erasure.py` gives it the name of its base, so code generation does
not know refinements.

The alias of a declared type becomes the symbol of that type, as an import with `as` does. Any
other alias keeps its type (`src/analyzer/type_aliases.py`). No later stage knows aliases.

Tests: `tests/analyzer/test_type_aliases.py`, `tests/analyzer/test_refinements.py`, `tests/e2e/test_native_refinements.py`, and
`tests/parser/test_parser_refinements.py`.

## See also

- [Pure Functions](046-pure-functions.md)
- [Design by Contract](047-design-by-contract.md)
- [Static Verification](055-static-verification.md)
- [Primitive Types](003-primitive-types.md)
- [Result and Try](018-result-and-try.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Linked refinements to pure predicates, contracts and verification.
