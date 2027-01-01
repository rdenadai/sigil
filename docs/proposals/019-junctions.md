---
sep: 019
status: implemented
proposed: 2026-09-11
approved: 2026-10-06
implemented: 2026-10-22
superseded-by:
categories: [fundamentals, collections]
depends-on: [004]
related: [009, 022]
---
# Junctions

> **Status:** implemented. Native coverage includes nested distribution,
> collection snapshots, stored `range[byte]`, `range[int8]`, `range[int32]`,
> and `range[int64]` values, and callable members. Member conversions without
> lowering are rejected during semantic analysis.

**Guide:** [Junctions](../lang/03-advanced/04-junctions.md). **Example:** [`18-junctions.sl`](../examples/03-advanced/18-junctions.sl).

## Overview

Junctions are runtime values containing zero or more ordered members. `any`
models existential alternatives; `all` models universal requirements. Both
modes preserve their members and distribute operations across them. They differ
when a boolean result is collapsed: `any` uses OR and `all` uses AND.

## Aliases

After a dot, `any` and `all` are names of methods, as in `mask.all()`.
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

A number literal in a constructor takes the type of its place or of the other
operand, exactly as it does alone: `total == any(1, 2)` works for an `int64`,
`any[float64]` holds the `float64` nearest to `0.1` for `any(0.1)`, and
`any[int8]` rejects `any(300)` with the error for `300`. A literal beside a junction
takes the type of the members when they all have one type. A member that is no
literal keeps its type.

### Distributed operations

Arithmetic, comparisons, unary operators, logical operators, member reads,
member writes, indexing, iteration, and calls distribute over junction
members. The operation must be valid for every possible member type; otherwise
analysis fails. Member reads and calls require the member types to support the
same operation with compatible signatures.
A call of a static method distributes over its arguments as a call of a function,
through a class, `Self`, a type parameter, or a module. A constructor does the same,
and `Size(any(1, 2))` with a refined type checks each member and gives an `any[Size]`.
Each member converts to the type of its parameter by the rules of an ordinary
argument: to a union, an `Option`, a base class, a protocol, a wider number, or
the base of a refined type. This holds for functions, methods, static
methods, closures, `super`, and the methods of collections.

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
whole junction, and so does one annotated with `Option[any[...]]` or
`Option[all[...]]`, also as a member of a `Union`. Calls distribute only for parameters expecting ordinary
value types, `Option[string]` among them. A junction whose members need a wider
type or a protocol is converted wherever it is stored: in a variable, a field,
a collection, a tuple, an `Option` or a `Result`. `if value is any[int32]:` and a
match arm such as `found: any[int32] => ...` read the junction out of an
`Option[any[int32]]`. The branches of a ternary and the arms of a `match` are two junctions of
one mode, or no junctions. When the place holds a junction and other values, as
`Option[any[int32]]` and `Union[Option[any[int32]], bool]` do, they can be both:
`found ? any(1, 2) : None`. If multiple ordinary parameters receive junctions, their values form a
Cartesian product. The function is checked for every concrete member-type
combination.

A method of an object, a collection or a string distributes over a junction in the same way:
`numbers.contains(any(1, 9))` is `any(true, false)`, as `any(1, 9) in numbers` is. The
receiver and the arguments evaluate once. A method that changes its collection, such as
`append`, takes no junction, because it would run once for each member.

An operand or an argument that is not a junction is the value itself in every
call, not a copy: in `door.open(any(80, 81))` and `account + any(first, second)`,
what the method writes to `self` stays in the object, as in `open(door, any(80, 81))`.
That holds for each form of a method call. `super.open(any(80, 81))` runs the method of
the base class for each member, and a call on a value of type `T: Protocol` runs the
method of the type argument. The receiver is evaluated once.

A call that ends a `linear` or `affine` variable cannot distribute
([SEP-025](025-linear-types.md#paths)).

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
A junction in a field of another object works as one in a variable:
`d.each.n`, `d.each.run()` and `d.each.n := 0` use each member of `d.each`.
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
view preserving the source mode. An out-of-range index stops the program with
the index, the length and the position.
Iteration visits members in stored order and binds each loop variable to a
one-member junction view. These views do not alter the original junction.
Map iterator `Entry[K, V]` members expose distributed `.key` and `.value`
reads, including further field reads on class-valued entries.
Field reads through nested junctions distribute recursively and preserve each
level's `any` or `all` mode.

### Boolean collapse and narrowing

Junctions collapse only where a `bool` is expected: the conditions of `if`,
`loop`, ternaries, and assertions, the guards of `match` arms, boolean variables,
arguments, and returns. `any[bool]` collapses with OR;
`all[bool]` collapses with AND. Unary `not` distributes and preserves the
junction mode.

For a direct condition of the form `if values <op> scalar`, where `values` is a
flat junction identifier, the true branch gets a branch-local view of members
whose comparison passed; the `else` branch gets members whose comparison
failed. The predicate runs once per member and the scalar expression runs once.
The original junction remains unchanged after the `if`. Narrowing does not
apply to aliases, nested junctions, compound conditions, `loop` conditions, or
arbitrary call expressions.

### Effects

The parts of a junction expression may perform effects (SEP-022): the members of a
constructor, the operands, an index, a receiver, a written value, an argument, and
the sequence of a loop. They evaluate once, left to right, before the operation
distributes. An omitted default that performs also runs once.

A call that distributes cannot run a function, method, constructor, or callable
with effects of its own for each member. The analyzer reports `E0431` at the call.
A parameter that takes the whole junction makes one call, which may have effects.

### Async functions

A call that distributes cannot start one `Task` for each member: nothing can await
an `any[Task[...]]`. The analyzer reports `E0382` at the call. Keep the values in a
list, and loop over it with one `Task` for each value. A parameter that takes the
whole junction makes one call, which gives one `Task`. For the same reason, a member
of a junction literal cannot be a `Task`, or a tuple, `Option`, or collection that
holds one (`E0382`).

### Printing and failure behavior

`print`, `string()`, and interpolation format junctions as `any(1, 'x')` or `all(1, 2)`, preserving member
order and nested junctions. Strings use quoted, escaped form. Every member type
must have a supported print representation; unsupported member types are a
compile-time error.

Cartesian result size may grow multiplicatively. Runtime allocation size
calculations must be checked; allocation failure follows the runtime's
existing allocation-failure behavior.

## Status

Implemented across the parser, the analyzer, code generation, and the runtime:
constructors, printing, operators, calls, class member access and writes,
indexing, iteration, boolean collapse, narrowing in a direct condition, nested
junctions, member conversions, stored ranges, and callable members. A member
conversion without native lowering, such as widening the element type of a
range, is rejected during analysis, also by `--check`.
Parts of a junction expression that suspend are lowered in every function with
effects, in handler clauses, and in the computation of a `handle`.

The coverage program is [`18-junctions.sl`](../examples/03-advanced/18-junctions.sl).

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

## Revision history

### Update — 2026-12-28

- Linked junction evaluation to operator rules and the related collection and effect
  contracts.
