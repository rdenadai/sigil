---
sep: 015
status: implemented
proposed: 2026-09-11
approved: 2026-09-12
implemented: 2026-09-22
superseded-by:
categories: [fundamentals]
depends-on: [006]
related: [043, 049]
---
# Match

> **Status:** implemented

**Guide:** [Pattern Matching](../lang/02-intermediate/07-match.md). **Example:** [`14-match.sl`](../examples/02-intermediate/14-match.sl).

The parser accepts an indented `match` statement with expression arms and a
`match` expression in a declaration or return position. Patterns include
OR-patterns, ranges, bindings, tuple/object destructuring, guards, and a final
wildcard rule. Analyzer typing, binding scope, and branch result unification
are implemented.

```sigil
match value:
  0 => 'zero'
  1 => 'one'
  _ => 'other'
```

```sigil
let label = match value:
  1..=10 as n if n % 2 == 0 => 'even'
  _ => 'other'
```

The complete syntax is defined in `src/parser/sigil.ebnf`. Match lowering
evaluates the subject once, tests arms in source order, evaluates guards after
structural bindings, and joins expression results with a typed LLVM `phi`.
Statement arms evaluate and discard their results before joining at the merge
block.

## Edge cases

- An arm whose whole pattern is `_` must be the final arm. This includes
  `_ as name` and an OR-pattern with `_` as an alternative. A guarded
  `_ if condition` can fail, so it may appear before the final arm.
- `_` inside another pattern, as in `Ok(_)`, `(1, _)` or `Point { x: _ }`, may
  appear in any arm. It matches like a name and binds nothing.
- The final arm must be such a `_` arm without a guard, an irrefutable tuple pattern,
  or a rest-only list pattern. See [SEP-033](033-surface-ergonomics.md).
  A match whose arms cover every value of a `bool`, a `Result`, a tuple, a record, or a class
  needs none of these, and may still end with one: see [SEP-043](043-union-type-patterns.md#coverage-of-parts).
  A bare name as the final arm still needs `_ as name` there. Without one of these,
  a missing case that a pattern can name is error `E0320`, and any other one `E0376`.
- Identifier patterns bind the matched value into the arm body and
  any guard on the same arm.
- OR-pattern alternatives must define the same bindings with the same types.
- A pattern name cannot be bound more than once in one arm.
- Range endpoints must be integer constants matching the subject type, and
  the start cannot exceed the end.
- Struct fields must be unique and must exist on the matched class or nominal record; omitted
  fields are allowed.
- An unguarded irrefutable pattern makes all following arms unreachable.
- Without a declared type, an arm that is an empty literal takes the type of the
  other arms, and an arm that is `None` makes the result an `Option`. See
  [Empty and Ambiguous Literals](009-collections.md#empty-and-ambiguous-literals).
  A match whose arms are all `None` is error `E0373`.
- `match` statements discard arm results. Use `return match value:` when a
  function must return the selected value.

## See also

- [Result and try](018-result-and-try.md)

## Revision history

### Update — 2026-12-28

- Linked pattern matching to control flow, union patterns and sum types.
