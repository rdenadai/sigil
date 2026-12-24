---
sep: 010
status: implemented
proposed: 2026-09-11
approved: 2026-09-11
implemented: 2026-09-14
superseded-by:
---
# Ranges

> **Status:** implemented

**Guide:** [Ranges and Iteration](../lang/02-intermediate/02-ranges.md). **Example:** [`09-ranges.sl`](../examples/02-intermediate/09-ranges.sl).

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
A range is a value that cannot change, so `==` compares its content: the start, the stop,
the step, and whether the stop is included, as the program gives them. `0..3` and `0..=2`
have the same elements and are different, and so are the empty ranges `0..0` and `1..1`.
Equal ranges have equal hashes, so a range can be a map key. `is` compares the identity.
A range does not convert to a fixed array. `range(...) |> to_list()` gives a list
([SEP-029](029-lazy-pipeline-operations.md)).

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

- [Control flow](006-control-flow.md) for `for` syntax.
- [Operators](004-operators.md) for precedence and assignment.
