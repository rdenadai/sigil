---
sep: 015
status: partial
proposed: 2026-09-11
approved: 2026-09-12
implemented: 
superseded-by:
---
# Match

> **Status:** partial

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

The complete syntax is defined in `src/parser/sigil.ebnf`. Code generation
remains separate work.

## Edge cases

- The wildcard `_` must be the final arm; non-final `_` is rejected.
- Identifier patterns bind the matched value into the arm body and
  any guard on the same arm.

## See also

- [Result and try](../03-advanced/018-result-and-try.md)
