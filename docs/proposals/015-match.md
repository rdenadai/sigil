---
sep: 015
status: implemented
proposed: 2026-09-11
approved: 2026-09-12
implemented: 2026-09-22
superseded-by:
---
# Match

> **Status:** implemented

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

- The wildcard `_` must be the final arm; non-final `_` is rejected.
- The final arm must be an unguarded `_`, an irrefutable tuple rest pattern,
  or a rest-only list pattern. See [SEP-033](033-surface-ergonomics.md).
- Identifier patterns bind the matched value into the arm body and
  any guard on the same arm.
- OR-pattern alternatives must define the same bindings with the same types.
- A pattern name cannot be bound more than once in one arm.
- Range endpoints must be integer constants matching the subject type, and
  the start cannot exceed the end.
- Struct fields must be unique and must exist on the matched class or nominal record; omitted
  fields are allowed.
- An unguarded irrefutable pattern makes all following arms unreachable.
- `match` statements discard arm results. Use `return match value:` when a
  function must return the selected value.

## See also

- [Result and try](018-result-and-try.md)
