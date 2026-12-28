---
sep: 014
status: implemented
proposed: 2026-09-11
approved: 2026-09-23
implemented: 2026-10-03
superseded-by:
categories: [metaprogramming]
depends-on: [007, 012]
related: [027, 058]
---
# Decorators

> **Status:** implemented. Module functions/classes and local functions can be
> decorated in single-file programs and imported modules.

**Guide:** [Decorators](../lang/02-intermediate/06-decorators.md). **Example:** [`13-decorators.sl`](../examples/02-intermediate/13-decorators.sl).

## Overview

`@` is syntax sugar for applying a callable to the declaration that follows.
The decorated name continues to refer to the callable result. Decorator
expressions are evaluated once at module initialization, before `main` runs;
dependencies initialize first. Local function decorators are evaluated each
time execution reaches that local declaration.

## Syntax

```text
decorator = '@', expression, newline, declaration
```

A decorator expression may be a call or another expression accepted by the
normal expression parser. The decorated target is a module-level function or
class, or a local function. `main`, class-member methods, local classes, and
other statements are rejected. A method takes only `@finishes`, an attribute of the
compiler ([SEP-025](025-linear-types.md)); a decorator cannot have that name.

## Semantics

For a stack, expressions evaluate top-to-bottom; results apply bottom-to-top,
as in Python:

```text
@outer(config)
@inner
fn work(...): ...
```

is equivalent to `work = outer(config)(inner(work))`. Each expression runs
once per declaration application. A generic declaration has one application
per emitted concrete specialization. Every function decorator must accept and
return a callable with the original positional parameter and result types.
The decorated declaration retains its parameter names and defaults for
call-site binding. A class decorator
receives `ClassValue[T]` and must return the same nominal class identity;
replacing a class with another type is rejected. `ClassValue[T]` is opaque and exists only for decorator
signatures, not as a general class-metatype API. `main` cannot be decorated
because it has a process ABI.

**Effect typing ([SEP-022](022-effects.md)):** evaluating
each decorator expression and applying its result contribute effects when the
declaration executes, not when the decorated function is later called. A local
decorator with `Blocking` is therefore rejected inside an async function;
module-level application runs before the async executor starts. The decorated
name adopts the effective effects of the returned Callable, even if they
differ from those of the original function. The parameter type of the decorator
must declare every user effect of the function (`E0384`); a function that
blocks keeps `Blocking` whatever the decorator declares. Parameter and result types still
follow the rule above; later calls cannot erase effects added by a wrapper.
Original parameter defaults also remain bound to the decorated name with their
own call-time effects. Omitting an argument evaluates its default and checks
those effects even if the returned Callable is pure; supplying the argument
skips the default. Aliases and `Callable` annotations cannot erase these
immediate effects.

## Examples

```sigil
fn trace(label: string) -> Callable[Callable[int32, int32], Callable[int32, int32]]:
    fn decorate(wrapped: Callable[int32, int32]) -> Callable[int32, int32]:
        print(label)
        return wrapped
    return decorate

@trace('admin')
fn process(value: int32) -> int32:
    return value

fn register(component: ClassValue[Service]) -> ClassValue[Service]:
    print('registered')
    return component

@register
class Service:
    name: string = 'default'
```

## Edge cases

- Blank and comment-only lines may stand between a decorator and the next
  decorator or its declaration.
- A decorator must be followed by a supported declaration; decorating an
  expression is a parse error.
- Function decorators that change parameter or return types are rejected.
- A class decorator that returns a different class identity traps at runtime.
- Decorators share their line with the `@` symbol and the expression; the
  next line must begin the declaration.
- `@derive(...)` ([SEP-058](058-core-protocols.md#deriving)), `@finishes`
  ([SEP-025](025-linear-types.md)), and `@repr(C)` ([SEP-038](038-ffi.md)) are attributes of
  the compiler, not decorators.
- Stacked decorators are stored in declaration order in the AST.
- Generic functions, classes, and local functions are supported. Class-member
  methods and local classes are not.

## See also

- [Modules and imports](013-modules.md) for the symbols decorators typically
  consume.
- [Functions](007-functions.md) for declarations that decorators
  precede.
- [Macros](027-macros.md) for the other metaprogramming surface.
- [SEP index](README.md)

## Implementation

Implemented across parser, analyzer, codegen, and native execution for
single-file programs and imported modules. Runnable coverage program:
[`13-decorators.sl`](../examples/02-intermediate/13-decorators.sl).

## Revision history

### Update — 2026-12-28

- Recorded functions and classes as decorator prerequisites and linked the related
  metaprogramming designs.
