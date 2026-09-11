# Ranges

> **Status:** parser-only

## Overview

Range expressions create AST nodes with a start bound, an end bound, and an
operator identifying exclusive or inclusive spelling. They can appear as
general expressions and as the iterable expression in a `for` statement.

## Syntax

```text
range = expression, ('..' | '..='), expression
```

Range operators bind below logical expressions and above ternary and
assignment expressions in the current parser. The parser accepts expressions
on both sides, subject to its normal expression rules.

## Semantics

`..` records an exclusive endpoint and `..=` records an inclusive endpoint.
The parser does not enumerate values, select a step, validate bound types, or
define descending iteration. Those are analyzer or runtime responsibilities.

## Examples

```sigil
for i in 0..3:
  print(i)

let exclusive = 1..4
let inclusive = 1..=4
let computed = start..limit + 1
```

## Edge cases

- `..<` is rejected by the lexer with a targeted error.
- `....` and other runs of four or more dots are invalid.
- Descending bounds parse, but their iteration behavior is not defined here.
- A range is not a string or collection literal; it has its own AST node.
- A missing bound or missing `:` in a `for` statement is a parse error.

## See also

- [Control flow](../01-basics/06-control-flow.md) for `for` syntax.
- [Operators](../01-basics/04-operators.md) for precedence and assignment.
