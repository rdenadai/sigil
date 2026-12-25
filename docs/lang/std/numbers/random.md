# `std.numbers.random`: Random Numbers

**Status: implemented.**

`std.numbers.random` makes random numbers for games, simulations, and tests, and random bytes
for secrets. The two are apart, because they need different things:

```sigil
import std.numbers.random as random

fn main() -> None:
    let rng = random.seeded(42)
    print(rng.int_between(1, 6))        # 2, in every run
    print(rng.choice(['red', 'blue']))
```

| You need | Use |
|---|---|
| the same values in each run | `random.seeded(seed)` |
| other values in each run | `random.from_system()` |
| a password, a key, a token, a session id | `random.secure_bytes(count)` |

**Never use an `Rng` for a secret.** Whoever sees some of its values can compute the
rest, also when the seed came from the system.

Run [`26-random.sl`](../../../examples/02-intermediate/26-random.sl) for a complete program.

## Making a generator

```text
fn seeded(seed: int64) -> Rng
fn from_system() -> Rng
```

A seed gives the same values on every machine and in every version of Sigil, so a
program can store a seed instead of the values. There is no generator behind the scenes:
make one at the start, and pass it to the functions that need it.

## `Rng`

```text
fn int_between(low: int64, high: int64) -> int64
fn float() -> float64
fn bool() -> bool
fn choice[T](items: list[T]) -> T
fn shuffle[T](items: list[T]) -> None
fn sample[T](items: list[T], count: int64) -> list[T]
```

- `int_between` includes both ends, and every number has the same chance.
- `float` gives a number from 0 up to 1, and never 1.
- `choice` gives one element.
- `shuffle` changes the order of the list itself.
- `sample` gives a new list with `count` elements from different places, in random
  order, and leaves `items` as it is.

A call that has no answer breaks a [contract](../../04-expert/14-contracts.md) and stops the
program: `choice` of an empty list, a `count` that is negative or longer than the list, or
a `low` over `high`. The message shows the line of the call. `shuffle` of an empty list
does nothing.

A method changes the generator, so a [`pure`](../../04-expert/12-pure-functions.md) function
cannot take an `Rng` and draw from it. It can make its own with `seeded`, and so can
[`comptime`](../../04-expert/18-comptime.md); `from_system` and `secure_bytes` work in
neither.

An `Rng` does not go to another [worker](../concurrent/worker.md). Send each worker its own seed:

```sigil
let first = try worker.spawn(simulate, rng.int_between(0, 1000000000))
let second = try worker.spawn(simulate, rng.int_between(0, 1000000000))
```

## In async functions

Nothing in this module waits, so nothing needs `await`: call it in an `async fn` as in any
other function. Two Tasks can share an `Rng`, but the order in which they run decides who
gets which value. For the same values in every run, give each Task its own:

```sigil
async fn roll(rng: random.Rng) -> int64:
    let first = rng.int_between(1, 6)
    await time.sleep(time.milliseconds(10))
    return first + rng.int_between(1, 6)

async fn main() -> None:
    let red = spawn(roll(random.seeded(1)))
    let blue = spawn(roll(random.seeded(2)))
    print((await red) + (await blue))
```

## Secure bytes

```text
fn secure_bytes(count: int64) -> Result[list[byte], RandomError]
```

The bytes come from the system, and no program can predict them. `RandomError` has a
`message` and one of these reasons, from the enum `RandomReason`:

| `reason` | Cause |
|---|---|
| `InvalidArgument` | a negative `count` |
| `Unavailable` | the system refused, as a sandbox can |

[Standard library](../README.md)

Designed in: [SEP-060: Time and Random Numbers](../../../proposals/060-time-and-random.md).
