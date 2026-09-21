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

`Result` is the implemented success-or-failure value convention. The
expression form `try expression` propagates failure, while a `try`
statement provides a handler block. Ternary expressions retain `?`, so
error propagation does not use that symbol. `Result` is a conventional
domain type, not a special type declaration production.

Internally, `Err` uses tag `0` and `Ok` uses tag `1`. This is an LLVM codegen
detail, not a stable external ABI.
Pipeline failures are planned to use a concrete error record rather than a
process abort. This section is the canonical owner of its future shape and
codes; the iterator and pipeline proposals reference it.

```sigil
record PipelineError:
    code: string
    message: string
```

The initial stable codes are `source_mutated`, `negative_limit`, and
`negative_drop`. Allocation and construction failures are not part of this
initial code set; they remain process-level runtime failures until a separate
error contract is accepted.

The lazy iterator and pipeline proposals depend on the implemented Result
semantics for this future record, including managed string fields and a
compiler-owned unit representation for `Result[None, E]`.

## Per-feature status

| Feature | Status | Notes |
|---|---|---|
| `try expression` | implemented | Produces `TRY_EXPRESSION`, unwraps `Ok`, propagates `Err`, and requires the enclosing function to return a compatible `Result`. |
| `try:` statement | reserved | The grammar declares the production; current parser does not consume it. |
| `catch` / `finally` | reserved | Same as `try:`. |
| `Result` type | implemented | Generic type written `Result[T, E]`; `Ok(value)` and `Err(error)` use contextual typing and support distinct success and error payload types, including managed values in records, generics, and containers. `None` is not a valid payload arm. |
| `Result[None, E]` | reserved | No unit payload representation exists yet. `Ok(None)` and `Err(None)` are rejected. |
| `PipelineError` | reserved | This SEP owns the proposed record shape and stable pipeline codes. |

## Syntax

The intended value shape is commonly written as `Ok(value)` or `Err(error)`.
The grammar supports ordinary calls and custom type names, so these are valid
expression shapes and are typed by the analyzer:

```sigil
let success = Ok(42)
let failure = Err('bad input')
```

Until `match` or a dedicated Result projection is implemented, application
code can propagate a pipeline error with `try` from a compatible Result-returning
function. A special `main` return boundary is proposed for process-facing
errors:

```sigil
fn main() -> Result[None, PipelineError]:
    let rows = try read_rows() |> to_list()
    print(len(rows))
    return Ok(None)
```

When `main` returns `Ok`, the process exits with status `0`. When it returns
`Err(PipelineError)`, the compiler prints
`pipeline error [code]: message` to stderr and exits nonzero. The exact
nonzero status is an implementation detail; the error code and message are
the stable observable data. This boundary lets native tests observe errors
without requiring `match`.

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

The proposed lazy iterator and pipeline SEPs use the implemented
`Result[..., E]` and `try expression` semantics from this SEP. They still
require the reserved `Result[None, E]` unit representation and the future
`main` observation boundary above before their fallible terminals can be
implemented.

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
- [Iterator Values and Consumption](../../proposals/028-iterator-values-and-consumption.md)
- [Lazy Pipeline Operations](../../proposals/029-lazy-pipeline-operations.md)
