---
sep: 011
status: implemented
proposed: 2026-09-11
approved: 2026-09-11
implemented: 2026-09-14
superseded-by:
categories: [fundamentals]
depends-on: [007]
related: [029]
---
# Pipe Operator

> **Status:** implemented

**Guide:** [Pipe Expressions](../lang/02-intermediate/03-pipes.md). **Example:** [`10-pipe-operator.sl`](../examples/02-intermediate/10-pipe-operator.sl).

## Overview

The pipe operator connects a left expression to a restricted right-hand form.
The parser stores a `PIPE_EXPRESSION` node for each link and keeps chains
left-nested. Value forwarding and placeholder substitution are handled during
semantic analysis and code generation.

## Syntax

```text
pipe       = expression, { '|>', pipe_rhs }
pipe_rhs   = call_expression | member_access | identifier | placeholder_expression
placeholder_expression = '_', expression_operator, expression
```

The simple form names a callable. The call form supplies explicit arguments.
Both forms may be qualified: `value |> math.sqrt` is `math.sqrt(value)`, and
`value |> obj.scale(2)` is `obj.scale(value, 2)`. The piped value goes into
the last member of the chain, so the stage resolves like the plain call.
A static method of a generic class is a stage too: `3 |> Box[int32].of`. A
function stage takes type arguments in the call form only: `3 |> id[int32]()`.
The placeholder form uses `_` where the piped value is intended to participate
in an expression.

## Semantics

`value |> function` calls the function with `value`, and
`value |> function(arg)` puts it before the other arguments. The parser records
the left expression and the right-hand AST separately, and the analyzer resolves
the call. The parser rejects an implicit rebind where a
simple RHS identifier has the same name as the left identifier; `_` is required
for that intent.

Scalar propagation is defined here. Lazy collection operations are defined by
[SEP 029, Lazy Pipeline Operations](029-lazy-pipeline-operations.md)
and consume the iterator contract from
[SEP 028, Iterator Values and Consumption](028-iterator-values-and-consumption.md).

## Examples

```sigil
fn double(x: int32) -> int32:
  return x * 2

let result = 10 |> double
let adjusted = 10 |> _ + 5 |> _ * 2

let rows = (
  records
  |> filter(is_active)
  |> transform(normalize)
  |> take(100)
  |> to_list()
)
```

A stage on its own line needs the parentheses: outside brackets a statement ends
at its line break ([SEP-001](001-comments-and-layout.md)).

## Edge cases

- The RHS must be an identifier, a member access, a function call, or a
  placeholder expression.
- Literals and arbitrary parenthesized RHS expressions are not accepted as
  pipe RHS forms. A member chain must end at the callable: `x |> a.f().g` is
  rejected.
- A bare `_` is lexed as the placeholder token; names such as `_value` are
  ordinary identifiers.
- Pipe chains are left-nested.
- Lazy collection stages are not part of this scalar SEP. Use the explicit
  `transform`, `filter`, `skip`, `take`, `to_list`, `reduce`, and `each`
  operations from SEP 029; `map` remains the `map[K, V]` collection type name.
- A pipe never maps a function over a collection. `values |> double` is an error
  (`E0385`) that says to write `values |> transform(double)`.

## See also

- [Operators](004-operators.md) for expression precedence.
- [Variables](002-variables.md) for binding pipe results.

## Revision history

### Update — 2026-12-28

- Recorded function calls as the basis for pipe forwarding. Linked the lazy pipeline
  rules separately.
