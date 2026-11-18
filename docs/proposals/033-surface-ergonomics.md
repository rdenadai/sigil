---
sep: 033
status: partial
proposed: 2026-09-22
approved: 2026-11-04
implemented:
superseded-by:
---
# Surface Ergonomics

> **Status:** partial. Tuple and record `let` destructuring are implemented;
> spread expressions and option chaining remain proposed.

This SEP groups three closely related expression conveniences: destructuring
`let`, spread expressions, and option chaining. They reuse existing pattern,
record, collection, and `OptionType` concepts without introducing a second
pattern language.

## Motivation

Common data movement currently requires repetitive temporary bindings and
explicit matches. These forms make existing language constructs concise while
keeping type checking, ownership, and evaluation rules explicit.

## Syntax

### Destructuring `let`

`let` accepts irrefutable tuple and record patterns:

```sigil
let (x, y) = point
let Person { name, age } = person
let Point { x: px, y: py } = origin
let (first, _) = pair
let (first, ...remaining) = (1, 2, 3)
```

The declaration grammar changes from an identifier target to a pattern target.
The existing `let name: Type = expression` form remains unchanged.
Bindings work inside functions and at module scope, including `export let`.
Fixed tuple patterns can end in one `...name` to bind the remaining elements as
a fixed tuple, or `..._` to discard them. Nested tuples and nominal records may be combined;
records may omit fields and generic arguments are inferred from the source.
The initializer is evaluated once. Bindings retain the source's frozen values.
Without rest, tuple arity must match exactly; with rest, the source must contain
at least the preceding elements. `(name)` groups a pattern, `(name,)` matches a
singleton tuple, and `(...rest,)` captures the entire tuple. Empty rest has type
`tuple[]`. Duplicate binding names and duplicate or unknown fields are errors.
See [`18-destructuring.sl`](../examples/02-intermediate/18-destructuring.sl).

### Spread

The existing `...` token is extended to collection literals, named record
literals, calls, and patterns:

```sigil
let all = [...first, ...second]
let updated = Config { ...base, port: 443 }
let total = add(...arguments)
match values:
    [head, ...tail] => head
    [] => 0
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
arity in the first implementation. A spread of a linear value consumes that
value according to SEP 025; non-linear spread follows the ordinary copy rules.

For `Option[T]`, `value?.member` has type `Option[U]` when `member` has type
`U`. `left ?? right` requires `left: Option[T]` and `right: T`, returning `T`.
Both operators short-circuit and preserve left-to-right evaluation order. The
operators are new tokens: `?.` binds like member access, while `??` binds more
loosely than comparisons and more tightly than `and`/`or` according to the
operator table in SEP 004.

## Examples

```sigil
let (name, age) = person
let copy = Config { ...base, debug: true }
let display = user?.name ?? 'Anonymous'
```

The spread and option examples are proposed syntax.

## Edge cases

- A field named in the pattern but absent from the record is an error; omitted
  fields need no `_`.
- Rest patterns (`...tail`) are new syntax and are not currently accepted by
  the match parser.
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
- Whether `?.` may invoke a method with named arguments once the call target is
  lowered.

## Status

Tuple and record destructuring `let` is implemented. Tuple rest is limited to
fixed tuples and must be last. Spread, option chaining, `const` destructuring,
class patterns, and variadic tuple destructuring remain unimplemented.

## See also

- [Match](015-match.md)
- [Records](016-records.md)
- [Result and Try](018-result-and-try.md)
- [Linear and Affine Values](025-linear-types.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
