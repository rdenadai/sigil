# Dependency injection

**Status: partial.** The native compiler implements it. The Python reference
compiler does not accept these programs. See
[SEP-123](../../proposals/123-dependency-injection-and-managed-resources.md)
and the [implementation notes](../../development/sep-123-implementation.md),
which list what is refused.

`@inject` binds parameters of a function to provider functions. A provider
that returns `Resource[T]` or `Resource[T, E]` hands off a value at its one
`yield`, and the code after the `yield` releases it when the call ends.

```sigil
fn basket() -> Resource[list[int32]]:
    let items: list[int32] = []
    print('open')
    yield items
    print('close')

@inject(cart=basket)
fn count(cart: list[int32], item: int32) -> int32:
    cart.append(item)
    return int32(cart.len())

fn main() -> None:
    print(count(7))
```

This prints `open`, `close` and `1`. A caller can supply a value by name,
as in `count(8, cart=mine)`; then no provider runs for it.

A provider can be imported: `from storage import db` or `storage.db`. Its
names mean what they mean in the module that declares it.

## Failures

A provider that returns `Resource[T, E]` can fail in setup or release. The
function that injects it returns a `Result` whose error type accepts `E`.
The first failure is the result. A release that fails after that writes one
line to standard error.

## Asynchronous scopes

An `async fn` can inject `async` providers and providers that do not block.
The release runs after the body has ended, also when the scope is cancelled,
and a cancel does not interrupt it. A synchronous function cannot inject an
`async` provider.

A cancel that arrives while a provider setup awaits cancels that work. If the
work still ends with a value, the provider takes it and its release runs. So a
value that an `await` acquired and an `await` releases must reach `yield`
before another `await`, `try` or `return`; split such a setup into two
providers. An error that the cancel replaces writes one line to standard error.

## Loans

The compiler borrows a resource to the call. It refuses a use that it cannot
prove harmless, such as returning the value, storing it or capturing it in a
function that escapes. An `async` function can borrow it in a direct `await`,
if it has no `finally`. A provider cannot hand off a value that a module also
holds.

The runnable examples are
[`42-injection.sl`](../../examples/02-intermediate/42-injection.sl) and
[`21q-async-injection.sl`](../../examples/04-expert/21q-async-injection.sl).

[Previous: Matrices](11-matrices.md) | [Intermediate](README.md) | Next: [Advanced](../03-advanced/README.md)

Designed in: [SEP-123: Dependency Injection and Managed Resources](../../proposals/123-dependency-injection-and-managed-resources.md).
