# Result and Try

> **Status:** reserved

## Overview

`Result` is the planned success-or-failure value convention. The planned `?`
operator propagates failure, while a `try` statement provides a handler block.
The grammar contains `try` statements and expressions plus the postfix `?`
propagation form. `Result` is a conventional domain type, not a special type
declaration production.

## Syntax

The intended value shape is commonly written as `Ok(value)` or `Err(error)`.
The grammar supports ordinary calls and custom type names, so these are valid
expression shapes even though their meanings are not implemented:

```sigil
let success = Ok(42)
let failure = Err('bad input')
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

The expression form is `try expression`:

```sigil
let value = try parse('42')
```

## Semantics

Successful computation should carry a value; failed computation should carry
an error. Propagation should preserve the first unhandled failure and transfer
control to the nearest matching handler. `finally` is intended for cleanup
regardless of success or failure.

## Status

The `Result` type, `?` propagation, and `try` syntax are present in the
normative grammar, but parser, analyzer, and runtime support are incomplete.

## Edge cases

- `try:` is a statement and must be followed by an indented block.
- `try expression` is an expression and does not use a colon.
- A catch pattern is optional; `catch as name` is also allowed by the grammar.
- A `finally` clause follows all catch clauses.

## See also

- [Match expressions](../02-intermediate/13-match.md)
- [Control flow](../01-basics/06-control-flow.md)
- [Functions](../01-basics/07-functions.md)
