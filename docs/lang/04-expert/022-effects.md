---
sep: 022
status: reserved
proposed: 2026-09-11
approved: 
implemented: 
superseded-by:
---
# Algebraic Effects

> **Status:** reserved

## Overview

Effects declare named operations. A computation can perform an operation, and a
handler can intercept it. Handlers resume the suspended operation or abort the
handled computation.

## Syntax

The canonical surface uses explicit operation declarations, an effect clause on
function signatures, qualified `perform` calls, and handler clauses:

```sigil
effect IO:
  fn read(prompt: string) -> string
  fn write(text: string) -> None

fn greet() -> None & {IO}:
  let name: string = perform IO.read('name?')
  perform IO.write(`hello, {name}`)

fn main() -> None:
  handle greet():
    effect IO.read(prompt) => resume 'mocked'
    effect IO.write(text) => resume None
```

`resume value` supplies the result of the suspended `perform`. `abort value`
exits the handled computation early; its value must match the computation's
return type.

## Semantics

Resuming continues the operation's suspended computation. Aborting terminates
the handled computation with a compatible return value. Operations not handled
by the nearest handler propagate outward. A missing compatible handler is a
static error once effect checking is implemented.

`handle expression:` returns the handled expression's normal return type. It
does not wrap that result in `Option`.

## Status

Effect typing, continuation behavior, handlers, and parser support are not
implemented. The syntax is reserved, but the canonical design is fixed around
qualified operations and explicit `resume`/`abort` actions.

## Edge Cases

- Effect operation declarations use `fn` signatures and no body.
- Function effects use `-> Return & {Effect, ...}`.
- `perform` uses a qualified operation such as `IO.read(value)`.
- Handler clauses use `effect Effect.operation(args) => resume|abort value`.
- Unhandled effects propagate to an outer handler or produce an analysis error.

## See Also

- [Functions](../01-basics/007-functions.md)
- [Match](../02-intermediate/015-match.md) for consuming effect-produced values.
- [Try and Result](../03-advanced/018-result-and-try.md)
- [Regions and cleanup](024-regions.md)
