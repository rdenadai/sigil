---
sep: 014
status: partial
proposed: 2026-09-11
approved: 2026-09-23
implemented: 
superseded-by:
---
# Decorators

> **Status:** partial. Decorator syntax is parsed; semantic application and
> runtime invocation remain incomplete.

## Overview

Decorators apply an expression to the declaration that immediately follows
them. The parser records the decorator expression and wraps the decorated
declaration. Decorator invocation and ordering belong to the analyzer and
runtime stages.

## Syntax

```text
decorator = '@', expression, newline, declaration
```

A decorator expression may be a call or another expression accepted by the
normal expression parser. The decorated declaration must be a function or
class declaration.

## Semantics

A `DECORATOR` AST node stores the decorator expression and the wrapped
declaration. Multiple decorators stack top-to-bottom and apply bottom-up.
Each decorator expression is evaluated in the surrounding scope and the
result is applied to the next declaration.

## Examples

```sigil
@trace('admin')
fn process(value: int32) -> int32:
  return value

@logged
@with_timeout(500)
fn handle(request: Request) -> Response:
  return respond(request)
```

## Edge cases

- A decorator must be followed by a declaration; decorating an expression is
  a parse error.
- The decorated declaration must be a `fn` or `function` definition or a
  `class` definition; other statements are rejected.
- Decorators share their line with the `@` symbol and the expression; the
  next line must begin the declaration.
- Stacked decorators are stored in declaration order in the AST.
- Decorator invocation, side effects, and metadata access are not part of
  parser behavior.

## See also

- [Modules and imports](013-modules.md) for the symbols decorators typically
  consume.
- [Functions](007-functions.md) for declarations that decorators
  precede.
- [Macros](027-macros.md) for the other metaprogramming surface.
- [Intermediate index](README.md)
