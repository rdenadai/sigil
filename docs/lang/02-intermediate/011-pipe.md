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

Scalar propagation is defined here. Lazy collection operations are defined by
[SEP 029, Lazy Pipeline Operations](../../proposals/029-lazy-pipeline-operations.md)
and consume the iterator contract from
[SEP 028, Iterator Values and Consumption](../../proposals/028-iterator-values-and-consumption.md).

## Examples

```sigil
fn double(x: int32) -> int32:
  return x * 2

let result = 10 |> double
let adjusted = 10 |> _ + 5 |> _ * 2
let called = 10 |> double(2)

let rows = records
  |> where(is_active)
  |> transform(normalize)
  |> limit(100)
  |> to_list()
```

## Edge cases

- The RHS must be an identifier, a function call, or a placeholder expression.
- Member access, literals, and arbitrary parenthesized RHS expressions are not
  accepted as pipe RHS forms by the current parser.
- A bare `_` is lexed as the placeholder token; names such as `_value` are
  ordinary identifiers.
- Pipe chains are left-nested.
- Lazy collection stages are not part of this scalar SEP. Use the explicit
  `transform`, `where`, `drop`, `limit`, `to_list`, `reduce`, and `for_each`
  operations from SEP 029; `map` remains the `map[K, V]` collection type name.
- The previous analyzer-only behavior that treated `collection |> callable` as
  implicit mapping is not the future contract. Once SEP 029 is accepted,
  `values |> double` must be rewritten as `values |> transform(double)` and
  `|> collect` as `|> to_list()`. Scalar values continue to use ordinary
  forwarding.

## See also

- [Operators](../01-basics/004-operators.md) for expression precedence.
- [Variables](../01-basics/002-variables.md) for binding pipe results.
