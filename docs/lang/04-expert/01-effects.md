# Algebraic Effects

**Status: implemented.** [SEP-022](../../proposals/022-effects.md)
defines the design. Synchronous handlers run natively with multi-shot and
ownership coverage. Operation values may be `complex` or unions of any members,
including records, tuples, options, and classes. Async Task integration is
specified in [SEP-023](../../proposals/023-async-await.md). A call through a
callable binding that may be reassigned must pass every argument: defaults
belong to the function declaration, not to the `Callable` type.

Use an effect when one function should describe an operation and its caller
should decide how to provide it. A greeting can request a name without
deciding whether that name comes from a terminal or a fixed test value.

## Provide Input With a Handler

```sigil
effect Names:
    fn read(prompt: string) -> string:
        ...

fn greet() -> None & {Names}:
    let name = perform Names.read('name?')
    print(`Hello, {name}!`)

fn main() -> None:
    handle greet():
        effect Names.read(prompt):
            print(`Request: {prompt}`)
            return resume 'Ada'
```

Run [`20c-effect-input.sl`](../../examples/04-expert/20c-effect-input.sl).
It does not wait for keyboard input:

```text
Request: name?
Hello, Ada!
```

`& {Names}` tells the caller which effect `greet` can perform. At `perform`,
the greeting pauses and the surrounding handler receives the prompt. The
handler prints it, then `resume 'Ada'` makes the suspended `perform` evaluate
to `'Ada'`. The greeting resumes on the next line and prints its message.
`Names` is a user-declared effect. The built-in `input()` instead carries the
compiler-owned `Blocking` effect, which cannot be performed directly. A function
without an effect clause can still print or change a variable of the module; to
rule that out too, declare it as a [pure function](12-pure-functions.md).

## Abort, Resume Again, and Clean Up

A handler can also `abort` the handled computation with a compatible value
instead of resuming it. Synchronous continuations are multi-shot: a handler
can resume the same operation more than once, cloning suspended locals while
sharing heap objects. The handler stays active during each resumed branch.
A clause can use the value a `resume` returns, also inside a larger
expression or a loop, for example to keep the best result of several resumed
branches.
See [`20-effects.sl`](../../examples/04-expert/20-effects.sl) for abort and
multi-shot examples, and
[`20b-effects-result-catch.sl`](../../examples/04-expert/20b-effects-result-catch.sl)
for interaction with `Result` recovery.

Each completed clone and the discarded original run their due `finally` once.
This also holds when a clause aborts after an outer clause has resumed more
than once: `finally` runs once per continuation copy. Below, `guarded` prints
its cleanup line in a `finally`, and `Limit.check` is performed only when the
picked value is 2. The first resumed branch completes and prints the line.
The second branch reaches `Limit.check`, whose clause aborts; the abort
discards that branch and the original frame, and each prints the line too. The
line appears three times, then `-2`:

```sigil
let stopped: int32 = handle guarded():
    effect Choice.pick():
        let first: int32 = resume 1
        let second: int32 = resume 2
        return first + second
    effect Limit.check(value) => abort -value
print(stopped)
```

The full program is in
[`20-effects.sl`](../../examples/04-expert/20-effects.sl).

Cleanup cannot `perform` or call a function with user effects. `print()` is
valid there.
In synchronous code, `input()` and helpers carrying only `Blocking` may run in
cleanup. `return` and handler-clause `abort` inside `finally` are rejected.
Loops over `Iterator[T]` are also rejected in `finally` because they can fail
with `PipelineError`. Loops over collections, ranges, and strings remain valid.
Any `try` expression in `finally` must be covered by an exhaustive catch inside
cleanup.

When a call at the end of a member chain, such as `box.items.append(perform
Name.get())`, has an argument that performs, the argument runs before the chain
is read, so a clause that reassigns `box.items` makes the call reach the new
list. A chain that starts with a call, such as `box.me().items.append(perform
Name.get())`, runs that call once, after every argument.

## Surface ergonomics

Destructuring, spreads, `?.`, and `??` from
[SEP-033](../../proposals/033-surface-ergonomics.md) work across effects.
Destructuring evaluates the initializer before publishing bindings or writing
destinations, and each resumed branch applies the pattern to its own result.
An abort publishes nothing and releases temporary values. Spreads keep their
order and ownership, and `?.` and `??` keep short-circuiting while their
operands suspend. A handler clause can destructure the value of `resume`. See
the [SEP-033 effect integration notes](../../proposals/033-surface-ergonomics.md#effect-integration)
for related limits and
[operators](../01-basics/05-operators.md). The examples here are synchronous;
the `std.io` module is specified by
[SEP-040](../../proposals/040-concurrent-executor-and-async-io.md).

[Expert](README.md) | Next: [Async](02-async.md)

Designed in: [SEP-022: Algebraic Effects](../../proposals/022-effects.md), [SEP-033: Surface Ergonomics](../../proposals/033-surface-ergonomics.md).
