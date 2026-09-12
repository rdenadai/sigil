# Result and Try

> **Status:** mixed. See per-feature status below.

## Overview

`Result` is the planned success-or-failure value convention. The
expression form `try expression` propagates failure, while a `try`
statement provides a handler block. Ternary expressions retain `?`, so
error propagation does not use that symbol. `Result` is a conventional
domain type, not a special type declaration production.

## Per-feature status

| Feature | Status | Notes |
|---|---|---|
| `try expression` | parser-only | Produces `TRY_EXPRESSION`. Analyzer still has to type the wrapped expression and enforce a `Result`-shaped return. |
| `try:` statement | reserved | The grammar declares the production; current parser does not consume it. |
| `catch` / `finally` | reserved | Same as `try:`. |
| `Result` type | reserved | Intended as a conventional domain type, not a special declaration production. |

## Syntax

The intended value shape is commonly written as `Ok(value)` or `Err(error)`.
The grammar supports ordinary calls and custom type names, so these are valid
expression shapes even though their meanings are not implemented:

```sigil
let success = Ok(42)
let failure = Err('bad input')
```

The expression form is `try expression`:

```sigil
fn compute(input: string) -> Result[int32, string]:
    let parsed = try parse(input)
    return Ok(parsed)
```

A grammar-shaped `try` statement has handlers and an optional `finally` block:

```sigil
try:
  let value = parse('42')
  return value
catch error:
  raise error
finally:
  log('finished')
```

## Semantics

Successful computation should carry a value; failed computation should carry
an error. Propagation should preserve the first unhandled failure and transfer
control to the nearest matching handler. `finally` is intended for cleanup
regardless of success or failure.

## Status

The `Result` type and `try:` block syntax are reserved. `try expression`
parses and is wired through `tests/parser/test_parser_future_syntax.py`,
but analyzer and runtime support remain incomplete.

## Edge cases

- `?` is the ternary operator and stays in that role. Error propagation
  uses `try expression`. See [Operators](../01-basics/04-operators.md).
- `try:` is a statement and must be followed by an indented block.
- `try expression` is an expression and does not use a colon.
- A catch pattern is optional; `catch as name` is also allowed by the grammar.
- A `finally` clause follows all catch clauses.

## See also

- [Match expressions](../02-intermediate/14-match.md)
- [Control flow](../01-basics/06-control-flow.md)
- [Functions](../01-basics/07-functions.md)
- [Operators](../01-basics/04-operators.md) for the ternary `?` and
  math aliases.
