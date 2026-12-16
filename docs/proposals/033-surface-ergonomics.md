---
sep: 033
status: partial
proposed: 2026-09-22
approved: 2026-11-04
implemented:
superseded-by:
---
# Surface Ergonomics

> **Status:** partial. Destructuring, fixed-tuple call spread, list/record
> spread, option chaining, and option coalescing are implemented. Integration
> with effects is partial.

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
tuple. Exact-length variadic patterns and longer prefixes are not supported in
declarations. Duplicate binding names and duplicate or unknown fields are errors.
See [`18-destructuring.sl`](../examples/02-intermediate/18-destructuring.sl).

### Destructuring assignment

`(left, right) := (right, left)` updates existing bindings as a statement. Tuple
and record patterns may contain initialized mutable names and `_`; duplicate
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
`??` are implemented. Selected combinations with effects are covered by native
tests; effect integration is not complete.

## Edge cases

- A field named in the pattern but absent from the record is an error; omitted
  fields need no `_`.
- List, tuple, and record rest patterns are supported in `match`. Variadic
  tuple patterns require one head and a final rest, as in declarations.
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

Tuple, record, and class destructuring `let` and `const` are implemented.
Tuple and record assignment is implemented; class assignment patterns remain
unavailable. Tuple rest must be last. A nonempty variadic tuple supports a
single head and required final rest (`...tail` or `..._`); other variadic declaration patterns remain
unavailable. Fixed and variadic tuples containing `complex` support native
lowering. List and tuple patterns with an optional final rest and named
record rest are implemented in `match`; record rest also works in declarations and
assignment. List and record spread are implemented. Call spread supports fixed
tuples in function calls, constructors, and methods, including generic
functions, named arguments and defaults. Fixed tuple spreads can distribute
junction arguments in functions and methods. `print`, `len`, `abs`, `iter`,
`next`, `to_list`, `Ok`, and `Err` support fixed tuple spreads mixed with
positional arguments, provided they contribute exactly one argument.
`min`, `max`, and `range`
support fixed tuple spreads mixed with positional arguments, as do `take`,
`skip`, `transform`, `filter`, `reduce`, and `each`. `input` accepts empty
tuple spreads and evaluates them before reading input. `??` unwraps one option layer and evaluates its fallback
only for `None`. `?.` supports fields and methods, including named arguments and
defaults, and flattens an already-optional result.

### Partial effect integration

The following behavior is covered for selected forms. Other combinations remain
pending parser, analyzer, codegen, and native test support.

- When combined with effects, evaluate the initializer before publishing
  bindings or writing assignment destinations. Each resumed branch applies
  the pattern to its own result. Aborting before completion releases temporary
  values without publishing bindings or performing partial destination writes;
  already-executed effects are not undone.
- Selected list, record, and fixed-tuple call spreads preserve evaluation order
  and managed values across suspension and resumed branches.
- Selected optional method calls support multiple effectful arguments, named
  arguments, fixed-tuple spreads, scalar defaults, and managed arguments and
  results including strings, lists, tuples, records, and classes.
  Selected effectful optional method calls can be bound or used as the left
  operand of coalescing, including effectful fallbacks. Selected calls also
  support effects in omitted default parameters, including references to
  earlier parameters and the receiver, as well as effectful method bodies.
  Selected optional field and method accesses also support effectful receivers,
  including a receiver, argument, and method body that each suspend.
  Effectful coalescing supports scalar, `string`, and `list` payloads, plus
  selected bindings with records, classes, tuples, arrays, maps,
  sets, and nested options. Selected bindings and returns accept a performed
  operation on the left and an effectful fallback, preserving short-circuiting.
  Selected fallbacks can also call an effectful function; coalescing assignments
  support local, class-member, and destructuring destinations. Selected
  destructuring declarations also accept an effectful coalescing initializer.
  Pure left operands and fallbacks that embed multiple performed operations in
  a larger expression are also supported. An optional method result may feed
  an effectful fallback.
  Other operand types and expression forms remain unsupported.
- Selected effectful functions return `complex`, optional `complex`, and
  tuples or records containing them, including supported generic records and
  selected combinations with strings, lists, sets, maps, nested aggregates,
  and options of those values. Nested options containing `complex` are also
  supported in selected operations, captured values, returns, and coalescing.
  Record rest bindings can be captured across a
  later suspension and used for selected list operations.
  Selected operations and returns also support `Result` variants containing
  `complex`, optional `complex`, strings, supported unions and collections,
  and selected records and tuples. Selected optional results support effectful
  coalescing, including when both operands suspend.
  Handler clauses preserve ownership across multiple resumes and aborts.
  Selected conditional clauses support destructuring and tuple rest, including
  nested conditionals. Selected handler matches support destructuring and
  effectful guards, including comparisons, optional method calls with effectful
  receivers, arguments, defaults or method bodies, short-circuiting `and`/`or`,
  shadowed names and selected `complex` fields. Selected consecutive handler
  matches and matches inside conditionals support effectful guards. A subsequent
  `perform` can suspend after the match. Selected handler loops also allow
  matches with effectful guards, followed by `break`, `continue`, conditional
  loop control, another `perform`, or destructuring declarations and
  assignments. Tested patterns include records, record rest, classes, fixed
  tuples and variadic head/rest; other handler forms remain incomplete.
- Selected effect operations and returns support unions of `bool`, `byte`,
  `char`, `int8`, `int32`, `int64`, `float32`, `float64`, `complex`, `string`,
  lists, sets and maps, including selected options, results, tuples, record fields and
  coalescing fallbacks. Managed payloads retain their
  ownership across cloned continuations; other union members remain unsupported.

## See also

- [Match](015-match.md)
- [Records](016-records.md)
- [Result and Try](018-result-and-try.md)
- [Linear and Affine Values](025-linear-types.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
