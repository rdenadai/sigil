---
sep: 033
status: implemented
proposed: 2026-09-22
approved: 2026-11-04
implemented: 2026-12-17
superseded-by:
categories: [fundamentals]
depends-on: [004, 009]
related: [015, 043]
---
# Surface Ergonomics

> **Status:** implemented. Destructuring, fixed-tuple call spread, list and
> record spread, option chaining, and option coalescing are implemented,
> including their combination with effects.

**Guide:** [Destructuring](../lang/01-basics/02-bindings.md#destructuring), [Optional access](../lang/01-basics/05-operators.md#optional-access-and-fallback), [Spread](../lang/01-basics/07-functions.md#spread-a-tuple-into-arguments). **Example:** [`18-destructuring.sl`](../examples/02-intermediate/18-destructuring.sl).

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
is written. The old values are released after every destination has its new one.
Field and index targets and compound assignment are not supported.

### Tuple literals as the source

When the source is a tuple literal, the pattern takes it apart before anything can
hold it. Each name then takes its value directly, as a declaration or assignment of
its own would, and not the frozen copy that a tuple keeps
([SEP-009](009-collections.md#deep-immutability)):

```sigil
(left, right) := (right, left)   # the same two lists, and both can still change
let (same, _) = (counter, 1)
same.count := 2                  # changes `counter`
```

- The values are evaluated from left to right, and all of them before any name is
  bound or written.
- The rule applies to nested literals under nested patterns. A name for a nested
  literal, as in `let (pair, x) = ((a, b), c)`, holds a tuple, so `a` and `b` are
  copied.
- `...rest` is a tuple: the values that it takes are frozen copies.
- A `match` on a tuple literal follows the same rule, unless an arm names the whole
  tuple, as in `(a, b) as pair`.
- A tuple from a variable, a call, or another expression such as `? :` keeps frozen
  copies, and its names get those.
- An object of a class that contains itself can be in such a literal, since nothing
  copies it.

See [`18b-swap-objects.sl`](../examples/02-intermediate/18b-swap-objects.sl).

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

List spread takes a list, set, array, variadic tuple, string, or range, and
preserves element order. An iterator, or an object with `iter`, works too, in a
function that returns `Result[..., PipelineError]` or `Result[..., Error]`
([SEP-058](058-core-protocols.md#iteration)). Its
elements join the type of the literal like single elements
([SEP-009](009-collections.md)), so `[...numbers, 'text']` is a list of a union.
Record spread is initially limited to named record literals; anonymous record
construction requires a separate structural-record decision. Later fields
override earlier fields. Call spread must have statically compatible tuple
arity in the first implementation. Implemented spread follows the ordinary copy
rules. Spreading a `linear` or `affine` variable only uses it ([SEP-025](025-linear-types.md)).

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

## Deferred

The implemented forms spread fixed-size tuples in calls and named records. Not part of this SEP:

- call spread of statically bounded lists;
- anonymous record spread, and whether it needs a distinct inferred record type.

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
in functions and methods. The methods that a type has from the compiler, as `equals`,
`compare` and `add`, take a spread too. `print`, `len`, `abs`, `iter`, `next`, `to_list`,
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

Effect lowering ([SEP-022](022-effects.md)) used to reject some programs that
use these forms. Since SEP-022 was completed, they all work: `perform` in a
ternary branch or a string template, clause locals of type `Option` of a record
or class, effectful `for` loops over lists of records, unions with record,
tuple or option members, and `name := match ...` in an effectful function.

## See also

- [Match](015-match.md)
- [Records](016-records.md)
- [Result and Try](018-result-and-try.md)
- [Linear and Affine Values](025-linear-types.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Recorded operator and collection prerequisites and linked related pattern syntax.

### Update — 2026-12-30

- Separated the deferred spread forms from the implemented ones.

### Update — 2027-01-01

- Updated the guide link after the spread section moved under the arguments of the functions page.
