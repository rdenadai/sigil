---
sep: 019
status: implemented
proposed: 2026-09-11
approved: 2026-10-06
implemented: 2026-10-22
superseded-by:
---
# Junctions

> **Status:** implemented. Native coverage includes nested distribution,
> collection snapshots, stored `range[byte]`, `range[int8]`, `range[int32]`,
> and `range[int64]` values, and callable members. Member conversions without
> lowering are rejected during semantic analysis.

## Overview

Junctions are runtime values containing zero or more ordered members. `any`
models existential alternatives; `all` models universal requirements. Both
modes preserve their members and distribute operations across them. They differ
when a boolean result is collapsed: `any` uses OR and `all` uses AND.

## Aliases

The mathematical symbols `∃` and `∀` are lexer aliases for `any` and `all`
respectively. They produce the same `TokenKeyword` as the ASCII form. The
full alias table lives in [Operators](004-operators.md).

## Syntax

Constructors accept zero or more values. Arguments evaluate once, left-to-right.
An empty constructor requires an expected junction type from its context:

```sigil
let possible: any[int32] = any(1, -2, 3)
let guaranteed: all[int32] = all(1, 2, 3)
let empty: any[int32] = any()
```

`any[T]` and `all[T]` allow any number of members assignable to `T`. Multiple
type arguments describe the allowed member types, not junction arity:

```sigil
let mixed: any[int32, string] = any(1, 'x')
let nested: any[all[int32], int32] = any(all(1, 2), 3)
```

Each member must be assignable to one of the listed types. Multiple type
arguments are alternatives for both modes; `all[T1, T2]` does not mean that one
member must satisfy both types. `any` and `all` use the same member-type rule;
they differ in boolean collapse mode.

## Semantics

### Construction and evaluation

Constructor arguments evaluate once, left-to-right, and their values and order
are preserved. Repeated values are not deduplicated. Nested junctions preserve
their levels and modes.

An unannotated constructor infers allowed member types from its values. An
empty `any()` or `all()` uses an expected junction type; without one, inference
is an error. Empty `any` collapses to `false`; empty `all` collapses to `true`.

### Distributed operations

Arithmetic, comparisons, unary operators, logical operators, member reads,
member writes, indexing, iteration, and calls distribute over junction
members. The operation must be valid for every possible member type; otherwise
analysis fails. Member reads and calls require the member types to support the
same operation with compatible signatures.
Distributed record members cannot bind protocol parameters until record boxing
is supported in junction call callbacks; analysis rejects those calls.

When one operand is a junction, the scalar operand is combined with each
member. When both operands are junctions, the operation uses a Cartesian
product, with the left member as the outer loop and right member as the inner
loop. Thus:

```sigil
any(1, 2) + any(10, 20)
```

produces `any(11, 21, 12, 22)`. The left member is the outer loop and the right
member is the inner loop. The result mode comes from the leftmost junction at
each nesting level; the original nested structure is preserved. All source
operand expressions evaluate once, left-to-right, before distribution. Each
distributed function or method call runs for every combination, including
calls with side effects. Distributed `and` and `or` do not short-circuit across
members. Omitted default expressions are evaluated once before distribution,
even when an empty junction produces no combinations. Defaults that reference
other parameters or `self` are rejected for distributed calls.
Omitted method defaults must also resolve to the same declarations on every
member; identical spelling in different modules is not sufficient.

A function parameter annotated with `any[...]` or `all[...]` receives the
whole junction. Calls distribute only for parameters expecting ordinary value
types. If multiple ordinary parameters receive junctions, their values form a
Cartesian product. The function is checked for every concrete member-type
combination.

Collection members are frozen snapshots within a junction. Read-only array,
list, set, and map methods distribute; `list.append`, `array.set`, and
`map.set` are rejected during analysis rather than trapping at runtime.
Map retyping fails at runtime if distinct keys become equal after conversion;
it never drops an entry silently.

Postfix `++` and `--` on mutable junction identifiers, qualified module
globals, or direct mutable class and protocol fields return the original
junction, then replace only that binding or field with the distributed
result. Other aliases continue to reference the original value. Integer
members use the ordinary checked overflow behavior (SEP-004). Local
functions capture their own binding by value (SEP-007).

A direct member write such as `counters.value := 0` writes the same scalar
value to every member. The receiver and right-hand expression evaluate once;
all member types must expose the same mutable field and accept that value.
Retyping class junction members as protocol values makes mutable snapshots:
writes through the converted junction leave the source unchanged, while an
external frozen protocol value remains protected from writes.
Snapshotting a cyclic class graph fails with `Cyclic class snapshot` rather
than recursing indefinitely.
Junction-valued right-hand expressions and indexed writes are rejected.
Chained writes through class fields, such as `boxes.inner.value := 0`, traverse
the original members without materializing an intermediate junction. The
receiver may expose a class-valued field through a protocol witness, and class
fields may themselves contain protocol values. Intermediate record fields are
not mutable targets. Reading `boxes.inner`
separately creates a junction of snapshots: later writes to that projected
junction do not change `boxes`.
Compound writes to numeric class or protocol fields snapshot the receiver and
each member's current field value before evaluating the scalar right-hand
expression once. They apply the operator to those saved values and produce a
junction of updated field values. `Option` numeric fields update their payload
and trap on `None`, matching SEP-004; integer overflow remains checked.
Writes through nested junction receivers visit every level in stored order,
preserve its mode, and evaluate the scalar right-hand expression once. Compound
writes return updated field values with the same nested shape.

`junction[index]` requires an integer index and returns a one-member junction
view preserving the source mode. Out-of-range indices fail at runtime.
Iteration visits members in stored order and binds each loop variable to a
one-member junction view. These views do not alter the original junction.
Map iterator `Entry[K, V]` members expose distributed `.key` and `.value`
reads, including further field reads on class-valued entries.
Field reads through nested junctions distribute recursively and preserve each
level's `any` or `all` mode.

### Boolean collapse and narrowing

Junctions collapse only where a `bool` is expected, including conditions,
boolean variables, arguments, and returns. `any[bool]` collapses with OR;
`all[bool]` collapses with AND. Unary `not` distributes and preserves the
junction mode.

For a direct condition of the form `if values <op> scalar`, where `values` is a
flat junction identifier, the true branch gets a branch-local view of members
whose comparison passed; the `else` branch gets members whose comparison
failed. The predicate runs once per member and the scalar expression runs once.
The original junction remains unchanged after the `if`. Narrowing does not
apply to aliases, nested junctions, compound conditions, `while`, or arbitrary
call expressions.

### Printing and failure behavior

`print` formats junctions as `any(1, 'x')` or `all(1, 2)`, preserving member
order and nested junctions. Strings use quoted, escaped form. Every member type
must have a supported print representation; unsupported member types are a
compile-time error.

Cartesian result size may grow multiplicatively. Runtime allocation size
calculations must be checked; allocation failure follows the runtime's
existing allocation-failure behavior.

## Status

Implementation proceeds in stages:

1. Parser forms and AST/type syntax are implemented.
2. Runtime storage and ownership, constructors, printing, operators, calls,
   class member access/writes, indexing, and iteration have focused coverage.
3. Boolean collapse and direct-condition branch views have focused native
   coverage.
4. Nested method calls with scalar or junction arguments and independent
    defaults preserve their levels and evaluate arguments once. Chained field
    access followed by a method call and direct writes through temporary
    junction receivers have native coverage. Free calls, local closures, and
    constructors also preserve nested levels and Cartesian argument order.
5. Numeric and managed member conversions, including `Option`, `Result`,
    fixed tuples, list, set, array, map snapshots, and iterator adapters, have
    focused native ownership coverage. Iterator adapters share their source's
    consumption state.
6. `range[byte]`, `range[int8]`, `range[int32]`, and `range[int64]` values
    survive storage, returns, iteration, and junction ownership; callable
    members support nested distributed calls, Cartesian arguments, and
    captured environments.
    Assignable member conversions without native lowering are rejected during
    semantic analysis, including range-element widening and unsupported tuple
    conversions. Typed effect checking belongs to SEP-022.

Expected integration points are `src/parser/{sigil.ebnf,generics.py,parser.py,
schema.py}`, `src/analyzer/{types.py,generics.py,analyzer.py}`,
`src/codegen/{codegen.py,expressions/builtins.py}`, `src/runtime/`, and
`src/main.py`. Junction visitors and lowering belong in new
`src/parser/junctions/`, `src/analyzer/junctions/`, and `src/codegen/junctions/`
mixins so oversized expression/typeops modules remain untouched. Add focused
tests under `tests/{parser,analyzer,codegen}/`, native behavior under
`tests/e2e/test_native_junctions.py`, and keep the reserved program tracked by
`tests/test_examples.py` until each pipeline stage works. No file-splitting
refactor is planned unless implementation proves one of these integration
points cannot remain isolated.

`18-junctions.sl` passes native E2E verification. Unsupported member-type
conversions fail during analysis, including on the filesystem-free `--check`
path.

## Edge cases

- `any()`/`all()` require an expected type; untyped empty constructors are
  inference errors.
- `and` and `or` are ordinary logical operators, not junction constructors.
- A junction is a distinct runtime value, not a collection. Indexing reads and
  iteration are supported; indexed writes are not.
- `any`/`all` type arguments list allowed member types, not runtime cardinality.
- Mixing `any` and `all` uses the leftmost junction mode, so operand order can
  affect boolean collapse.
- The Cartesian product size is multiplicative. Checked allocation overflow
  and allocation failure follow existing runtime behavior.

## See also

- [Operators](004-operators.md) for the math alias table.
- [Collections](009-collections.md)
- [Match expressions](015-match.md)
