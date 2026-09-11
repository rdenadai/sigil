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
  n := 1..=10 if n % 2 == 0 => 'even'
  _ => 'other'
```

The complete syntax is defined in `src/parser/sigil.ebnf`. Analyzer typing,
binding scopes, exhaustiveness, and code generation remain separate work.
