# Dependency injection

**Status: implemented.** Only the native compiler builds these programs: the
Python reference compiler does not accept them. See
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
work still ends with a value, the provider takes it and its release runs. So
in a provider whose release awaits, nothing that can leave, another `await`,
`try` or `return`, may follow the first `await` of the setup before `yield`,
however its value is kept; split such a setup into two providers. An error
that the cancel replaces writes one line to standard error.

The code after `yield` runs only after the handoff. A setup that fails or is
cancelled before it skips that code, also when the release does not await. Such
a provider may await again after it acquires, so it rolls back its partial work
itself, with `try` and `finally` around the later steps:

```sigil
async fn session() -> Resource[Session]:
    let opened = await connect()
    let handed = false
    try:
        await greet(opened)
        handed := true
    finally:
        if not handed:
            opened.close()
    yield opened
    opened.close()
```

## Tests

`@inject` goes before a `test` declaration as before a function: parameters
bind by name, or with `name=provider`. An injected parameter is not generated.
The other parameters form a property as usual, and a test with only injected
parameters runs once. Each run, also each generated case, replay and shrink
attempt, builds the graph again and releases it.

```sigil
fn basket() -> Resource[list[int32]]:
    let items: list[int32] = []
    print('open')
    yield items
    print('close')

@inject(cart=basket)
test 'fresh basket'(cart: list[int32]):
    assert cart.len() == 0
```

A test returns no `Result`, so the runner handles the errors of its providers.
A provider that fails in setup skips the body. The report and, with
`--format=json`, the `failures` of the result name the provider, its error
type, the phase (`setup`, `body` or `release`) and whether the failure is
secondary.

A failed assertion in the body, in a function that it calls or in a Task that
it started first cancels the other Tasks of the test and runs them to their
end, so that their `finally` blocks and releases run. Then it releases the
live scopes in reverse order, and the case stops. The Task that failed, and
those that wait for it, do not run again.

A property stops at a failure of a provider, with no shrinking and no saved
counterexample. A failed assertion in the body is shrunk when the releases
finish. A trap, a broken contract or a timeout while a scope is live leaves
its release undone: the report says `cleanup did not complete` (in JSON,
`"cleanup": "incomplete"`) and the case is not run again.

The executor runs the test when its body or a provider is asynchronous, and
then no provider may block.

The other parts of [SEP-122](../../proposals/122-unified-test-api.md) are not
available: a test takes no `@parametrize`, `@given` or `@case`, and no
provider is found in `conftest.sl`. Both are compile errors.

## Loans

The compiler borrows a resource to the call. It refuses a use that it cannot
prove harmless, such as returning the value, storing it or capturing it in a
function that escapes. It cannot be an argument of a method of another value,
as in `items.append(resource)`: which method runs is not checked. An `async`
function can borrow it in a direct `await`,
if it has no `finally`. A provider cannot hand off a value that a module also
holds.

The runnable examples are
[`42-injection.sl`](../../examples/02-intermediate/42-injection.sl) and
[`21q-async-injection.sl`](../../examples/04-expert/21q-async-injection.sl).

[Previous: Matrices](11-matrices.md) | [Intermediate](README.md) | Next: [Advanced](../03-advanced/README.md)

Designed in: [SEP-123: Dependency Injection and Managed Resources](../../proposals/123-dependency-injection-and-managed-resources.md). [SEP-122: A Unified Test API](../../proposals/122-unified-test-api.md).
