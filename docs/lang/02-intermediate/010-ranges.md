---
sep: 010
status: partial
proposed: 2026-09-11
approved: 2026-09-11
implemented: 
superseded-by:
---
# Ranges

> **Status:** partial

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
The analyzer validates integer bounds, and codegen supports ascending and
descending iteration, selecting a positive or negative default step from the
bounds. The parser does not enumerate values; execution remains a codegen
responsibility.
Materializing a range as a fixed array, such as `array(range(N))`, is deferred
until iterable materialization is specified.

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
- Descending bounds iterate downwards using `-1` as the default step.
- A zero step traps with `llvm.trap`; the inclusive endpoint
  `2147483647..=2147483647` exits after a single iteration.
- A range is not a string or collection literal; it has its own AST node.
- A missing bound or missing `:` in a `for` statement is a parse error.

## See also

- [Control flow](../01-basics/006-control-flow.md) for `for` syntax.
- [Operators](../01-basics/004-operators.md) for precedence and assignment.
