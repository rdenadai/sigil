---
sep: 033
status: implemented
proposed: 2026-09-22
approved: 2026-11-04
implemented: 2026-12-17
superseded-by:
---
# Surface Ergonomics

> **Status:** implemented. Destructuring, fixed-tuple call spread, list and
> record spread, option chaining, and option coalescing are implemented,
> including their combination with effects.

This SEP groups three closely related expression conveniences: destructuring
`let`, spread expressions, and option chaining. They reuse existing pattern,
record, collection, and `OptionType` concepts without introducing a second
pattern language.

## Motivation

Common data movement currently requires repetitive temporary bindings and
explicit matches. These forms make existing language constructs concise while
keeping type checking, ownership, and evaluation rules explicit.

## Syntax

### Destructuring declarations

`let` and `const` accept irrefutable tuple, record, and class patterns:

```sigil
let (x, y) = point
let Person { name, age } = person
let Point { x: px, y: py } = origin
let (first, _) = pair
let (first, ...remaining) = (1, 2, 3)
const (width, height) = (800, 600)
let Account { owner } = account
```

The declaration grammar changes from an identifier target to a pattern target.
The existing `let name: Type = expression` form remains unchanged.
Bindings work inside functions and at module scope, including `export let` and
`export const`. Every name introduced by `const` is non-reassignable, including
through imports and reexports. `const` does not add deep freezing to extracted
values beyond the source's existing rules.
Fixed tuple patterns can end in one `...name` to bind the remaining elements as
a fixed tuple, or `..._` to discard them. Nested tuples and nominal records may be combined;
records may omit fields and generic arguments are inferred from the source.
Class patterns extract accessible fields when the static type guarantees a
match, including inherited fields. They obey ordinary visibility rules and
bind field values rather than aliases of field slots; no downcast is implied.
The initializer is evaluated once. Bindings retain the source's frozen values.
Without rest, tuple arity must match exactly; with rest, the source must contain
at least the preceding elements. `(name)` groups a pattern, `(name,)` matches a
singleton tuple, and `(...rest,)` captures the entire tuple. Empty rest has type
`tuple[]` for fixed tuples. For a nonempty `tuple[T, ...]`, `(head, ...tail)`
binds `tail: Option[tuple[T, ...]]`: `None` for an empty tail, otherwise a frozen
tuple. `(...rest,)` binds the whole variadic tuple as `tuple[T, ...]`, not as an
`Option`, because a variadic tuple always holds at least one element.
Exact-length variadic patterns and longer prefixes are not supported in
declarations, because a variadic tuple only guarantees one element. Duplicate binding names and duplicate or unknown fields are errors.
See [`18-destructuring.sl`](../examples/02-intermediate/18-destructuring.sl).

### Destructuring assignment

`(left, right) := (right, left)` updates existing bindings as a statement. Tuple,
record, and class patterns may contain initialized mutable names and `_`; duplicate
destinations, including aliases of the same binding, are errors. The right side
is evaluated once, and every selected value is prepared before destinations are
written from left to right. If evaluating the right side fails, no destination
is written. Field and index targets and compound assignment are not supported.

### Spread

The existing `...` token is extended to collection literals, named record
literals, calls, and patterns:

```sigil
let joined = [...first, ...second]
let updated = Config { ...base, port: 443 }
let total = add(...arguments)
match values:
    [head, ...tail] => head
    [] => 0
    _ => 0
```

### Option chaining

`?.` propagates `None` through member access or a method call. `??` supplies a
fallback value:

```sigil
let name = user?.profile?.display_name ?? 'Anonymous'
```

## Semantics

Destructuring checks every selected field or tuple position. A named field absent
from the record and type mismatches are compile errors. `_` discards a value; no exhaustiveness
check is added to `let`.

List spread requires a list-compatible source and preserves element order.
Record spread is initially limited to named record literals; anonymous record
construction requires a separate structural-record decision. Later fields
override earlier fields. Call spread must have statically compatible tuple
arity in the first implementation. Implemented spread follows the ordinary copy
rules. Consumption of linear values remains pending [SEP-025](025-linear-types.md).

For `Option[T]`, `value?.member` has type `Option[U]` when `member` has type
`U`, unless `U` is already an option, in which case the result is `U`.
`left ?? right` requires `left: Option[T]` and a right operand assignable to
`T`, returning `T`.
Both operators short-circuit and preserve left-to-right evaluation order. The
operators are new tokens: `?.` binds like member access, while `??` binds more
loosely than comparisons and more tightly than `and`/`or` according to the
precedence rules in SEP 004.

## Examples

```sigil
let (name, age) = person
let copy = Config { ...base, debug: true }
let display = user?.name ?? 'Anonymous'
```

List and record spread, fixed-tuple call spread, list rest patterns, `?.`, and
`??` are implemented, including when their operands perform effects.

## Edge cases

- A field named in the pattern but absent from the record is an error; omitted
  fields need no `_`.
- List, tuple, and record rest patterns are supported in `match`. Variadic
  tuple patterns require one head and a final rest, or a rest alone, as in
  declarations.
  An unguarded, irrefutable tuple pattern, with or without a rest, can be the
  final arm instead of a wildcard; a refutable or guarded one is rejected.
  An unguarded rest-only list pattern can also be the final arm.
- Named record rest uses an explicit destination, for example
  `Config { host, ...rest: ServerSettings }`. The destination must declare
  exactly the remaining fields with the same resolved types. Fields are
  projected by name without evaluating defaults. `..._` discards them.
- `?.` on a non-`Option` value and `??` with a non-`Option` left side are type
  errors.
- Anonymous record spread and dynamically sized call spread are outside the
  initial implementation.

## Alternatives considered

- Add unrelated syntax for destructuring. Rejected; declaration patterns share
  tuple and record syntax with match patterns, while supporting only irrefutable
  bindings and also allowing empty tuples and nested discards.
- Make record spread mutate its source. Rejected; records remain immutable and
  literal construction is easier to reason about.
- Use `or` instead of `??`. Rejected because option coalescing has type-specific
  semantics and must not accept arbitrary truthy values.

## Open questions

- Whether call spread later accepts statically bounded lists in addition to
  fixed-size tuples.
- Whether anonymous record spread needs a distinct inferred record type.

## Status

Implemented end to end. Tuple, record, and class destructuring work in `let`,
`const`, and assignment, including nested patterns, discards, fixed tuple rest,
and named record rest. A nonempty variadic tuple supports `(head, ...tail)`,
`(head, ..._)`, and `(...rest,)`. Exact-length variadic patterns and longer
prefixes are rejected by design. Fixed and variadic tuples containing
`complex` support native lowering. List, tuple, and record rest patterns work
in `match`.

List and record spread are implemented. Call spread supports fixed tuples in
function calls, constructors, and methods, including generic functions, named
arguments and defaults. Fixed tuple spreads can distribute junction arguments
in functions and methods. `print`, `len`, `abs`, `iter`, `next`, `to_list`,
`Ok`, and `Err` accept fixed tuple spreads mixed with positional arguments,
provided they contribute exactly one argument. `min`, `max`, `range`, `take`,
`skip`, `transform`, `filter`, `reduce`, and `each` accept fixed tuple spreads
mixed with positional arguments. `input` accepts empty tuple spreads and
evaluates them before reading input.

`??` unwraps one option layer and evaluates its fallback only for `None`.
`?.` supports fields and methods, including named arguments and defaults, and
flattens an already-optional result.

<a id="partial-effect-integration"></a>

### Effect integration

Every form above can take its initializer, operands, arguments, receiver, or
fallback from a `perform` or from a call to an effectful function. This
includes optional method bodies and omitted defaults that perform, coalescing
chains where every operand suspends, performed `match` subjects with rest
patterns, and destructured `resume` results inside handler clauses.

- The initializer is evaluated before any binding is published or any
  assignment destination is written.
- Each resumed branch applies the pattern, or completes the spread or optional
  expression, with its own result.
- An abort before completion publishes no binding and writes no destination.
  Temporary values are released. Effects that already ran are not undone.
- `?.` and `??` keep short-circuiting: arguments and fallbacks that would not
  run without effects do not perform.

Native tests cover these forms under AddressSanitizer with single resumes,
repeated resumes, and aborts, for scalar and managed values including strings,
lists, sets, maps, arrays, tuples, records, classes, results, nested options,
and `complex`.

### Related limits in effects

These gaps belong to effect lowering ([SEP-022](022-effects.md)), not to the
forms of this proposal, but they also reject some programs that use them. They
do not keep this proposal partial: SEP-022 tracks them, and they fail the same
way without any form of this proposal.

- Effect operation results that are unions with record, tuple, or option
  members. These unions have a native value layout, but the effect lowering
  gate does not accept them yet. Unions of scalars, `complex`, `string`, lists,
  sets, maps, and classes work.
- A `perform` inside a ternary branch or inside a string template expression.
- Handler clause locals of type `Option` of a record or class.
- A `for` loop over a list of records whose body performs.
- In an effectful function, `name := match ...` leaks a managed value that an
  arm builds.

## See also

- [Match](015-match.md)
- [Records](016-records.md)
- [Result and Try](018-result-and-try.md)
- [Linear and Affine Values](025-linear-types.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
