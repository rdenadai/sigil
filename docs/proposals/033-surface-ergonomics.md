---
sep: 033
status: proposed
proposed: 2026-09-22
approved:
implemented:
superseded-by:
---
# Surface Ergonomics

> **Status:** proposed

This SEP groups three closely related expression conveniences: destructuring
`let`, spread expressions, and option chaining. They reuse existing pattern,
record, collection, and `OptionType` concepts without introducing a second
pattern language. The required grammar productions are new; the current parser
does not yet accept these forms.

## Motivation

Common data movement currently requires repetitive temporary bindings and
explicit matches. These forms make existing language constructs concise while
keeping type checking, ownership, and evaluation rules explicit.

## Syntax

### Destructuring `let`

`let` accepts the existing tuple and struct pattern forms from SEP 015:

```sigil
let (x, y) = point
let Person { name, age } = person
let Point { x: px, y: py } = origin
let (first, _) = pair
```

The declaration grammar changes from an identifier target to a pattern target.
The existing `let name: Type = expression` form remains unchanged.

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

Destructuring checks every selected field or tuple position. Missing fields and
type mismatches are compile errors. `_` discards a value; no exhaustiveness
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

These examples are proposed syntax and do not describe currently accepted
programs.

## Edge cases

- Destructuring a missing record field is an error; `_` explicitly discards it.
- Rest patterns (`...tail`) are new syntax and are not currently accepted by
  the match parser.
- `?.` on a non-`Option` value and `??` with a non-`Option` left side are type
  errors.
- Anonymous record spread and dynamically sized call spread are outside the
  initial implementation.

## Alternatives considered

- Add a new destructuring grammar separate from `match`. Rejected; patterns
  already provide the correct binding and type-checking model.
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

The feature is proposed. Implementation must update the normative grammar and
reuse `tuple_pattern`, `struct_pattern`, `ellipsis_literal`, record typing, and
`OptionType` rather than creating parallel representations.

## See also

- [Match](015-match.md)
- [Records](016-records.md)
- [Result and Try](018-result-and-try.md)
- [Linear and Affine Values](025-linear-types.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
