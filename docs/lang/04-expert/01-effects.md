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

A `handle` is an expression, and its result converts as a call result does: a
function that returns `Option[string]` can return a `handle` that ends in a
`string`.

## Abort, Resume Again, and Clean Up

A handler can also `abort` the handled computation with a compatible value
instead of resuming it. Synchronous continuations are multi-shot: a handler
can resume the same operation more than once, cloning suspended locals while
sharing heap objects. The handler stays active during each resumed branch.
A clause can use the value a `resume` returns, also inside a larger
expression or a loop, for example to keep the best result of several resumed
branches.

An iterator is one of the shared objects. When a `for` over an object or an
iterator (also `iter(m)` of a map) performs in its body, the first resumed branch
reads the rest of the values, and the next branch finds none. A loop directly over
a list or a set keeps its own position in each branch.
See [`20-effects.sl`](../../examples/04-expert/20-effects.sl) for abort and
multi-shot examples, and
[`20b-effects-result-catch.sl`](../../examples/04-expert/20b-effects-result-catch.sl)
for interaction with `Result` recovery.

A clause holds the same statements as a function with effects. This one skips the
lines that do not parse, asks an outer handler to report each of them, and
resumes with the first good line. `at` belongs to the function around the
`handle`, so the next request goes on where this one stopped:

```sigil
fn answer(lines: list[string]) -> Result[string, string] & {Audit}:
    let at: int32 = 0
    return handle greet():
        effect Lines.next(prompt):
            for i in at..int32(lines.len()):
                at := i + 1
                try:
                    return resume (try parse(lines.get(i)))
                catch error:
                    perform Audit.note(`{prompt}: {error}`)
                    continue
            return abort Err(`no {prompt}`)
```

The full program is
[`20d-effect-clauses.sl`](../../examples/04-expert/20d-effect-clauses.sl). A
`try` that no `catch` of the clause takes ends the clause with the error, as it
ends a function.

The clauses and the handled expression use the variables of the function around the
`handle` in place. Here the clause changes `seen` before the template reads it, so
the program prints `one, one`:

```sigil
let seen: string = 'none'
let text: string = handle `{perform Lines.next('first')}, {seen}`:
    effect Lines.next(prompt):
        seen := 'one'
        return resume 'one'
print(text)
```

A clause that performs an operation of an outer handler and still has code to run
after its `resume` is copied by each outer `resume`. Avoid this in a loop of
thousands of iterations: its time and memory grow with the square of the length.

A function with effects, or a clause, may declare local functions, with or without
effects of their own. They keep the values they captured while the function waits.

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

The same count holds when a clause performs an operation of an outer handler,
as `answer` does above: the outer `resume` runs a copy of all that is suspended,
the clause included, and the original runs its `finally` when it is dropped.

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

A call reads its receiver or its callee before the arguments, also when one of
these performs. In `cart.prices.append(perform Prices.of(product))`, a clause
that replaces `cart.prices` does not move the call to the new list. A value also
converts to the type of its place as in any function: a function that returns
`Union[int32, string]` may return the `int32` that an operation gives. See
[`20e-effect-values.sl`](../../examples/04-expert/20e-effect-values.sl).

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
