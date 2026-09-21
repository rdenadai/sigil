---
sep: 023
status: reserved
proposed: 2026-09-11
approved: 
implemented: 
superseded-by:
---
# Async, Await, and Yield

> **Status:** reserved

## Overview

Async functions can suspend while awaiting an expression. Generator functions
can suspend with `yield`, optionally yielding from another expression. The
grammar treats these as function modifiers and expressions/statements; it does
not define scheduling or generator runtime behavior. A future generator SEP
will depend on the compiler-owned `Iterator[T]` contract proposed by SEP 028.

## Syntax

`async` precedes a function declaration. `await` is an expression, and `yield`
is a statement with an optional expression or `from` source.

```sigil
async fn fetch_user(id: int32) -> User:
  let response = await http_get(`/users/{id}`)
  return await parse_json(response)

fn counter(start: int32) -> Callable[int32] -> int32:
  yield start
  yield from next_values(start)
```

## Semantics

Calling an async function should produce a schedulable computation rather than
performing all work immediately. `await` resumes after its operand completes.
`yield` suspends a generator and exposes its value; `yield from` delegates to
another source.

## Status

Scheduling, cancellation, generator state, and parser support are not
implemented. The grammar contains the `async`, `await`, and `yield` forms.

## Edge cases

- `await` requires an expression and is not a standalone declaration modifier.
- `yield` may omit its value.
- `yield from` requires a source expression.
- Async behavior does not follow from a function return type alone.
- Generator implementation is not part of SEP 028 or SEP 029; it requires a
  separate design for suspension state, local ownership, and finalization.

## See also

- [Functions](../01-basics/007-functions.md)
- [Primitive types](../01-basics/003-primitive-types.md)
- [Control flow](../01-basics/006-control-flow.md)
- [Iterator Values and Consumption](../../proposals/028-iterator-values-and-consumption.md)
