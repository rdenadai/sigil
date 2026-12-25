# Compile-Time Values

**Status: implemented.** Linux and macOS only.

`comptime` before an expression makes the compiler run it. The program holds only
the value:

```sigil
pure fn power(base: int64, exponent: int64) -> int64:
    return exponent == 0 ? 1 : base * power(base, exponent - 1)

const SIZE = comptime power(2, 3)
let values: array[int64, SIZE] = ![1, 2, 4, 8, 16, 32, 64, 128]
```

`SIZE` is 8 before the program starts, so it can be the length of an array. Without
`comptime`, a `const` is computed when the program starts, and its value is no length.

The function is an ordinary one. `power(3, 4)` elsewhere in the program still runs
when the program runs, and both give the same result, floats included.

`comptime` binds like `not` or a minus sign: `comptime power(2, 3) + 1` is the value
of the call, plus 1. Use parentheses for more: `comptime (power(2, 3) + 1)`.

## What it can run

The expression cannot have an effect: no `print`, no files, no change of a variable
of the module. It does not need the word [`pure`](12-pure-functions.md); the compiler
finds out.

It can read:

- literals, and other `comptime` values;
- functions, classes and constants of your modules, and `std` modules that need no
  system, such as `std.numbers.math`;
- a `const` of the function around it, when its value is known.

It cannot read a `let`, a parameter, `self` or a type parameter. This is `E0405`:

```sigil
fn area(side: int64) -> int64:
    return comptime power(side, 2)   # only a run knows `side`
```

## What it can return

A number, a `bool`, `byte`, `char` or `string`, and an array, list, set, map, tuple,
`Option`, [record](../03-advanced/01-records.md) or [enum](../03-advanced/08-enums.md) of such values, up
to 1 MiB. An object of a class, a function or a `Result` is `E0407`. On the way, a function
can use every kind of value:

```sigil
fn primes(limit: int32) -> string:
    let found: list[string] = []
    for number in 2..limit:
        if is_prime(number):
            found.append(`{number}`)
    return ' '.join(found)

const PRIMES = comptime primes(40)
```

A table of numbers is data of the program, so no code fills it at the start.

The program can hold a parsed table instead of its text:

```sigil
record Route:
    path: string
    port: int32

fn routes(text: string) -> map[string, Route]:
    let found: map[string, Route] = {}
    for line in text.split(';'):
        let parts = line.split('=')
        found.set(parts.get(0), Route { path: `/{parts.get(0)}`, port: int32(parts.get(1)) })
    return found

const ROUTES = comptime routes('web=8080;mail=25')
```

A `comptime` list is like a written one: each time the expression runs, it makes a new
list, so a change stays where it is made.

```sigil
fn numbers() -> list[int32]:
    let found = comptime [1, 2]
    found.append(3)
    return found          # [1, 2, 3] at each call
```

The names of a tuple are constants: after `const (WIDTH, HEIGHT) = comptime size()`,
`WIDTH` can be the length of an array.

The type of the value comes from the expression alone, and not from the place that
takes it. `comptime 0.1` is a `float32`, also in a `float64` variable, so write
`comptime float64(0.1)` for the full precision. A [refinement type](15-refinement-types.md)
gives its base type: when `next_port` returns a `Port`, write
`let port: Port = comptime next_port(80)`. The compiler checks the value again, and the
program does not. The parts of a collection, a tuple or an `Option` work the same way:

```sigil
type Port = int32 where 1 <= value <= 65535

const OPEN: list[Port] = comptime [80, 443]    # a list[int32] without the type
const BAD: list[Port] = comptime [80, 0]       # E0401: 0 is not a valid Port
```

## When it fails

A trap, a failed `assert` or a broken [contract](14-contracts.md) is an error of the
build:

```text
error[E0408]: the evaluation failed: integer overflow
  --> table.sl:7:13
   |
 7 | const BIG = comptime scaled(2)
   |             ^^^^^^^^
   = note: in 'scale', called by 'scaled'
```

So a `const` can prove a fact: if `check_table` asserts it, then
`const CHECKED = comptime check_table()` stops the build when it is false.

The evaluations of a module can take 10 seconds of processor time together. Each one can use 256 MiB of
memory and 8 MiB of stack. More is `E0409`, so an endless loop stops the build and does
not hang it.

## In the editor

`--check`, which the editor runs while you type, never writes a file. It uses the
runtime and the values that the last build left in the `build` folder. Before the first
build, or when a value takes longer than two seconds, the value is unknown. The check
then reports nothing about it: it accepts each length of an array that depends on it, and
takes it for a valid value of an `int8` or a [refinement type](15-refinement-types.md).
A build always reports the error.

## Calls without `comptime`

A build with `--optimize` looks for calls that could have `comptime`, and evaluates
them itself: the function has no effect, the arguments are known, and the result is a
number, a `bool`, `byte`, `char` or a short `string`. `--verbose` lists them:

```text
Evaluated: main.sl:49:11: power(...) is 81
```

This changes only the speed. The value is still no constant, so it cannot be the length
of an array. A call that fails or takes too many steps stays in the program.

`sigil lint` suggests `comptime` for such a call in a loop or in a `const` of a module,
and `--fix` writes it. See [`comptime-candidate`](../tools/linting.md#rules).

## Limits

- It does not run on Windows yet.
- A chain of an enum can have 64 values inside each other.
- Async code and C functions cannot run at compile time.

Run [`33-comptime.sl`](../../examples/04-expert/33-comptime.sl) for a complete program.

[Previous: Static verification](17-static-verification.md) | [Expert](README.md) | Next: [Memory safety](19-memory-safety.md)

Designed in: [SEP-051: Compile-Time Execution](../../proposals/051-compile-time-execution.md).
