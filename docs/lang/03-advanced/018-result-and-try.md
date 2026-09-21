---
sep: 018
status: partial
proposed: 2026-09-11
approved: 2026-09-12
implemented: 
superseded-by:
---
# Result and Try

> **Status:** partial. `Result[T, E]` constructors, heterogeneous payload codegen, and `try expression` codegen are implemented. `match` and handler statements remain unsupported.

## Overview

`Result` is the success-or-failure value convention. The
expression form `try expression` propagates failure, while a `try`
statement provides a handler block. Ternary expressions retain `?`, so
error propagation does not use that symbol. `Result` is a conventional
domain type, not a special type declaration production.

Internally, `Err` uses tag `0` and `Ok` uses tag `1`. This is an LLVM codegen
detail, not a stable external ABI.

## Per-feature status

| Feature | Status | Notes |
|---|---|---|
| `try expression` | codegen | Produces `TRY_EXPRESSION`, unwraps `Ok`, propagates `Err`, and requires the enclosing function to return a compatible `Result`. |
| `try:` statement | reserved | The grammar declares the production; current parser does not consume it. |
| `catch` / `finally` | reserved | Same as `try:`. |
| `Result` type | codegen | Generic type written `Result[T, E]`; `Ok(value)` and `Err(error)` use contextual typing and support distinct success and error payload types. `None` is not a valid payload arm. |

## Syntax

The intended value shape is commonly written as `Ok(value)` or `Err(error)`.
The grammar supports ordinary calls and custom type names, so these are valid
expression shapes and are typed by the analyzer:

```sigil
let success = Ok(42)
let failure = Err('bad input')
```

The expression form is `try expression`:

```sigil
fn compute(input: string) -> Result[int32, string]:
    let parsed: int32 = try parse(input)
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

Successful computation carries an `Ok` value; failed computation carries an
`Err` value. `try expression` evaluates its operand once, continues with the
unwrapped `Ok` payload, or returns the first compatible `Err` from the current
function. Managed payloads are retained or released according to ownership.
Handler statements and `finally` are reserved syntax and do not execute.

## Type naming

Algebraic generic types use TitleCase: `Option[T]`, `Result[T, E]`, and
`Union[T, U]`. Lowercase spellings remain accepted as aliases. Primitive and
collection types remain lowercase (`int32`, `list[T]`, `map[K, V]`).

`Option[T]` accepts either `None` or a value assignable to `T`; the analyzer
auto-wraps the latter for ergonomic declarations.

## Edge cases

- `?` is the ternary operator and stays in that role. Error propagation
  uses `try expression`. See [Operators](../01-basics/004-operators.md).
- `try:` is a statement and must be followed by an indented block.
- `try expression` is an expression and does not use a colon.
- A catch pattern is optional; `catch as name` is also allowed by the grammar.
- A `finally` clause follows all catch clauses.

## See also

- [Match expressions](../02-intermediate/015-match.md)
- [Control flow](../01-basics/006-control-flow.md)
- [Functions](../01-basics/007-functions.md)
- [Operators](../01-basics/004-operators.md) for the ternary `?` and
  math aliases.
