# Match

> **Status:** parser-only

The parser accepts an indented `match` statement with expression arms and a
`match` expression in a declaration or return position. Patterns include
OR-patterns, ranges, bindings, tuple/object destructuring, guards, and a final
wildcard rule. Analyzer typing, binding scope, exhaustiveness, and codegen
remain separate work.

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

The complete syntax is defined in `src/parser/sigil.ebnf`. Analyzer typing,
binding scopes, exhaustiveness, and code generation remain separate work.

## Edge cases

- The previous binding shape `n := pattern` is rejected inside a match
  arm. Use `pattern as n`. The `:=` operator is still valid in
  declarations and assignments (see [Variables](02-variables.md) and
  [Operators](../01-basics/04-operators.md)).
- The wildcard `_` must be the final arm; non-final `_` is rejected.
- Identifier patterns bind the matched value into the arm body and
  any guard on the same arm.

## See also

- [Result and try](../03-advanced/17-result-and-try.md)
