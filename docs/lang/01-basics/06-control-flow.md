# Control Flow

**Status: implemented.** See [SEP-006](../../proposals/006-control-flow.md).

Use `if` to choose an action, `loop` to repeat until a condition changes, and
`for` when you already have a sequence of values to visit.

## Choose One Branch

The branches of an `if` chain are checked in order. With `x = 3`, neither
comparison is true, so this example prints `positive (else branch)`:

```sigil
fn main() -> None:
    let x: int32 = 3
    if x == 0:
        print('zero')
    else if x < 0:
        print('negative')
    else:
        print('positive (else branch)')
```

Numbers are not conditions by themselves. Use `x != 0` to produce a `bool`
that tests whether a number is nonzero. An `if` can also combine the members of
a [boolean junction](../03-advanced/04-junctions.md#test-the-same-members-with-any-and-all)
into one branch decision.

## Repeat, Skip, or Stop

Start another program with this loop to see how `continue` and `break` affect
the counter:

```sigil
fn main() -> None:
    let x: int32 = 3
    loop x > 0:
        print(`Loop: {x}`)
        if x == 2:
            x -= 1
            continue
        if x == 1:
            break
        x -= 1
    print(`Stopped at: {x}`)
```

```text
Loop: 3
Loop: 2
Loop: 1
Stopped at: 1
```

At 3, the decrement at the end of the loop body brings `x` to 2. At 2, the
branch decrements `x` to 1 before `continue` skips the rest of that iteration.
Without that decrement, the program would keep seeing 2. At 1, `break` exits
before another decrement, so the final value is still 1.

Without a condition, `loop:` repeats until a `break` or a `return`. A loop that
has no `break` never reaches the code after it, so a function needs no `return`
there:

```sigil
fn next_multiple(number: int32, of: int32) -> int32:
    loop:
        number++
        if number % of == 0:
            return number

fn main() -> None:
    print(next_multiple(15, 7))
```

This prints `21`.

Use `for` instead when each value comes from a collection or range:

```sigil
fn main() -> None:
    for i in 0..3:
        print(i)
```

This prints `0`, `1`, and `2` on separate lines; `..` excludes the upper bound.
Run [`06-control-flow.sl`](../../examples/01-basics/06-control-flow.sl) for
these examples in one program.

`for` consumes ranges, arrays, lists, sets, `tuple[T, ...]` values, iterators,
[objects with `iter`](../03-advanced/02-protocols.md#iteration),
maps, and Unicode strings whose loop value is `char`. A tuple with a fixed number of elements, such as `(1, 'a')`, is not a
sequence: take it apart with `let (number, letter) = ...`. Iterator errors
require a `Result[..., PipelineError]` or `Result[..., Error]` return type and propagate through the enclosing
function or `try` handler.

A second name gives the position, counted from 0:

```sigil
fn main() -> None:
    for index, name in ['Ana', 'Bia']:
        print(`{index}: {name}`)
```

This prints `0: Ana` and `1: Bia`. The index is an `int64`. Ranges take one name only. A loop keeps the
collection it started with, even if its body gives the variable a new one.

A map gives its keys, or with two names each key with its value. When the elements are
tuples, a pattern in parentheses takes each of them apart, and `_` leaves a part out:

```sigil
fn main() -> None:
    let ages = {'Ana': 31, 'Bia': 27}
    for name in ages:
        print(name)
    for name, age in ages:
        print(`{name} is {age}`)

    let cities = [('Ana', 'Recife'), ('Bia', 'Natal')]
    for (name, city) in cities:
        print(`{name} lives in {city}`)
    for index, (name, _) in cities:
        print(`{index}: {name}`)
```

The entries come in the order in which their keys were added. The loop reads them from the
map and does not copy the keys first. To add or remove entries in the loop, go over a copy
of the keys, `for name in ages.keys():`, because a loop over the map itself can skip an
entry or visit a new one. See
[`06b-loops-over-pairs.sl`](../../examples/01-basics/06b-loops-over-pairs.sl).

[Previous: Operators](05-operators.md) | [Basics](README.md) | Next: [Functions](07-functions.md)

Designed in: [SEP-006: Control Flow](../../proposals/006-control-flow.md).
