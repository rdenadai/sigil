# Dependency injection

**Status: proposed.** The native compiler implements a part of it on its
development branch: synchronous providers and consumers of one module.
Imported providers and asynchronous forms are refused. The Python reference
compiler does not accept these programs. See
[SEP-123](../../proposals/123-dependency-injection-and-managed-resources.md)
and the [implementation notes](../../development/sep-123-implementation.md).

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

The compiler borrows a resource to the call. It refuses a use that it cannot
prove harmless, such as returning the value, storing it or capturing it.

[Previous: Matrices](11-matrices.md) | [Intermediate](README.md) | Next: [Advanced](../03-advanced/README.md)

Designed in: [SEP-123: Dependency Injection and Managed Resources](../../proposals/123-dependency-injection-and-managed-resources.md).
