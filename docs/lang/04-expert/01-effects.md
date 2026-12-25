# Algebraic Effects

**Status: implemented.** See [SEP-022](../../proposals/022-effects.md).
[Async](02-async.md) describes effects in code with `async`.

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
`Names` is an effect of your program. The built-in `input()` has the effect
`Blocking`, which belongs to the compiler: you cannot perform it. A function
without an effect clause can still print or change a variable of the module; to
rule that out too, declare it as a [pure function](12-pure-functions.md).

A `handle` is an expression, and its result converts as a call result does: a
function that returns `Option[string]` can return a `handle` that ends in a
`string`.

## Abort, Resume Again, and Clean Up

A handler can also stop the computation: `abort value` gives the result of the
`handle`, and the rest of the computation does not run. A handler can also resume
the same operation more than once. Each `resume` runs a copy of the function that
waits, with its own local variables. A `resume` that is the only one of its path and
the last step of the clause, as in all the examples above, needs no copy: it continues
the function itself. The copies share objects, such as lists and
class values. The handler stays active in each copy.
A clause can use the value a `resume` returns, also inside a larger
expression or a loop, for example to keep the best of several results.

An iterator is one of the shared objects. When a `for` over an object or an
iterator (also `iter(m)` of a map) performs in its body, the first copy
reads the rest of the values, and the next copy finds none. A loop directly over
a list, a set, or a map keeps its own position in each copy.
See [`20-effects.sl`](../../examples/04-expert/20-effects.sl) for examples of both, and
[`20b-effects-result-catch.sl`](../../examples/04-expert/20b-effects-result-catch.sl)
for effects together with `try` and `catch`.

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

A `finally` in the function that waits runs once when the clause ends with its only
`resume`. The function that waited goes on, and there is no copy. This prints `closed`
one time:

```sigil
fn asks() -> int32 & {Ask}:
    try:
        return perform Ask.ask()
    finally:
        print('closed')

let answer: int32 = handle asks():
    effect Ask.ask() => resume 5
```

The same is true for `return resume x`, also in each branch of an `if` or a `match`,
and for a clause that does not resume, or that aborts: the function is dropped, and its
`finally` runs once.

Every other `resume` runs a copy: when the clause uses its value, as in
`let r = resume 1`, when another `resume` may run before it, or when it is in a loop
or in a `try` with a `finally`. Then the `finally` runs once for
each copy, and once more for the function that waited, when it is dropped. Below,
`guarded` prints a line in a `finally`, and performs `Limit.check` only when the
picked value is 2. The first copy completes and prints the line. The second one
performs `Limit.check`, whose clause aborts: this drops the second copy and the
function that waited, and each prints the line. The line appears three times,
then `-2`:

```sigil
let stopped: int32 = handle guarded():
    effect Choice.pick():
        let first: int32 = resume 1
        let second: int32 = resume 2
        return first + second
    effect Limit.check(value) => abort -value
print(stopped)
```

A function cannot know which handler will answer it. Close a file or give back a lock in
its `finally` only when each handler of the effect ends with its only `resume`. If one of
them resumes in another way, do it in the function that holds the `handle`, whose
`finally` runs once.

The same rule holds when a clause performs an operation of an outer handler,
as `answer` does above. If the outer clause ends with its only `resume`, everything that
waits goes on. If not, its `resume` runs a copy of all that is suspended,
the clause included, and the original runs its `finally` when it is dropped.

The full program is in
[`20-effects.sl`](../../examples/04-expert/20-effects.sl).

A `finally` has these limits:

- It cannot `perform` or call a function that has effects of your program, also
  inside a `handle`. `print()` and `input()` are valid.
- It cannot `return` or `abort`.
- It cannot loop over an `Iterator[T]`, which can fail. Loops over collections,
  ranges and strings are valid.
- A `try` in it needs a `catch` for every error, inside the `finally`.

## Where an Operation Can Stand

`perform`, and a call of a function with effects, can stand wherever an expression
can: in an argument, a template, a condition, a list, a branch of a ternary or a
part of a [junction](../03-advanced/04-junctions.md). The order is the same as in
code without effects, and only the branch that is taken performs. See
[`20f-effect-places.sl`](../../examples/04-expert/20f-effect-places.sl).

A call reads its receiver or its callee before the arguments, also when one of
these performs. In `cart.prices.append(perform Prices.of(product))`, a clause
that replaces `cart.prices` does not move the call to the new list. A value also
converts to the type of its place as in any function: a function that returns
`Union[int32, string]` may return the `int32` that an operation gives. See
[`20e-effect-values.sl`](../../examples/04-expert/20e-effect-values.sl).

The expression that a `handle` runs can have several calls and operations too.
`resume` cannot stand in it, and `try` can stand only in the arguments of a single
call, because both leave the function around the `handle`. The error is `E0430`.
Bind the value first:

```sigil
let port: int32 = try parse(line)
let used: int32 = handle open(port) + perform Ports.offset():
    effect Ports.offset() => resume 100
```

A call through a variable of a `Callable` type must pass every argument, because
the default values belong to the function and not to the type.

## Destructuring, Spreads and Optional Values

Destructuring, spreads, `?.` and `??` work with values that perform. A
destructuring assigns its names after the whole value is ready, so an `abort`
assigns none of them. `cart?.save()` and `value ?? perform Prices.of('tea')` do not
perform when the left side decides the result. When `save` returns `None`,
`let done = cart?.save()` gives an `Option[None]`, which tells whether the method
ran. A clause can destructure the value of a `resume`. See
[operators](../01-basics/05-operators.md) and the
[notes in SEP-033](../../proposals/033-surface-ergonomics.md#effect-integration).

[Expert](README.md) | Next: [Async](02-async.md)

Designed in: [SEP-022: Algebraic Effects](../../proposals/022-effects.md), [SEP-033: Surface Ergonomics](../../proposals/033-surface-ergonomics.md).
