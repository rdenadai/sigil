---
sep: 011
status: partial
proposed: 2026-09-11
approved: 2026-09-11
implemented: 
superseded-by:
---
# Pipe Operator

> **Status:** partial

## Overview

The pipe operator connects a left expression to a restricted right-hand form.
The parser stores a `PIPE_EXPRESSION` node for each link and keeps chains
left-nested. Value forwarding and placeholder substitution are later-stage
semantics, not parser behavior.

## Syntax

```text
pipe       = expression, { '|>', pipe_rhs }
pipe_rhs   = identifier | call_expression | placeholder_expression
placeholder_expression = '_', expression_operator, expression
```

The simple form names a callable. The call form supplies explicit arguments.
The placeholder form uses `_` where the piped value is intended to participate
in an expression.

## Semantics

The language design treats `value |> function` as forwarding `value` to the
function and `value |> function(arg)` as adding it to the call. The current
parser does not perform either transformation. It records the left expression
and right-hand AST separately. It also rejects an implicit rebind where a
simple RHS identifier has the same name as the left identifier; `_` is required
for that intent.

## Examples

```sigil
fn double(x: int32) -> int32:
  return x * 2

let result = 10 |> double
let adjusted = 10 |> _ + 5 |> _ * 2
let called = 10 |> double(2)
```

## Edge cases

- The RHS must be an identifier, a function call, or a placeholder expression.
- Member access, literals, and arbitrary parenthesized RHS expressions are not
  accepted as pipe RHS forms by the current parser.
- A bare `_` is lexed as the placeholder token; names such as `_value` are
  ordinary identifiers.
- Pipe chains are left-nested.
- Lazy mapping and `.collect()` lowering are not implemented in analyzer or
  codegen.

## See also

- [Operators](../01-basics/004-operators.md) for expression precedence.
- [Variables](../01-basics/002-variables.md) for binding pipe results.
