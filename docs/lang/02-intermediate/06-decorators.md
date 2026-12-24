# Decorators

**Status: implemented.** Imported-module declarations are initialized with
their dependencies before `main`. Class-member methods and local classes are
not decorated; the only `@` of a method is
[`@finishes`](../04-expert/13-linear-and-affine.md). See
[SEP-014](../../proposals/014-decorators.md).

Decorators are Python-style syntax sugar for applying callables to supported
declarations. Expressions evaluate top-to-bottom and apply bottom-to-top. A
function decorator must return a callable with the same positional parameter
and result types; the declaration retains its parameter names and defaults. A
class decorator receives an opaque `ClassValue[T]` and must return that same
class identity. Module decorators run during dependency-ordered initialization
before `main`; local function decorators run when the local declaration
executes. Generic declarations receive one application per emitted
specialization.

```sigil
fn trace(prefix: string) -> Callable[Callable[int32, int32], Callable[int32, int32]]:
    fn decorate(wrapped: Callable[int32, int32]) -> Callable[int32, int32]:
        print(prefix)
        return wrapped
    return decorate

@trace('greeting')
fn greet(value: int32) -> int32:
    return value
```

A decorator of a function with a user effect names the effect in its parameter
type, such as `Callable[string] & {Ask}`. Its result type names it too, unless
the decorator handles the effect.

`@derive(...)`, `@finishes`, and `@repr(C)` are attributes of the compiler and call nothing.
[Derived methods](../03-advanced/02-protocols.md#derived-methods) describes the first.

See [`13-decorators.sl`](../../examples/02-intermediate/13-decorators.sl) for
an executable example with a closure-backed function decorator and class
registration. Imported-module decorators are covered by native integration
tests.

[Previous: Modules](05-modules.md) | [Intermediate](README.md) | Next: [Match](07-match.md)

Designed in: [SEP-014: Decorators](../../proposals/014-decorators.md).
