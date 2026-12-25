# `std.system.env`: Arguments and Environment

**Status: implemented.**

`std.system.env` reads the arguments a program was started with and its environment
variables:

```sigil
import std.system.env as env

fn main() -> None:
    for name in env.args():
        print(`hello, {name}`)
    print(env.get('GREETING') ?? 'no greeting')
```

Everything after the file name goes to the program:

```console
$ sigil run hello.sl Ana 'Bia Lima'
hello, Ana
hello, Bia Lima
no greeting
```

Run [`22d-program-arguments.sl`](../../../examples/02-intermediate/22d-program-arguments.sl)
for a complete program.

## Functions

```text
fn args() -> list[string]
fn get(name: string) -> Option[string]
fn vars() -> map[string, string]
```

- `args` gives the arguments after the program name.
- `get` gives the value of a variable, or `None` when it is not set.
- `vars` gives a copy of every variable.

To fill a record with the settings of a program, with types and defaults, use
[`std.system.settings`](settings.md).

No function fails or blocks, so `async` code can call them. Bytes that are not
UTF-8 become U+FFFD. Module initializers already see the arguments; tests run
with none.

Sigil cannot set a variable of its own program. [`std.system.process`](process.md) can
give one to a program it starts.

## Passing arguments

`sigil run` drops one `--` right after the file, so `sigil run hello.sl -- -- -v`
passes `--` and `-v`. `sigilc` needs the `--`: `sigilc hello.sl --run -- Ana`. A
built program takes them directly: `./build/hello Ana`.

[Standard library](../README.md)

Designed in: [SEP-057: Program Arguments and Environment](../../../proposals/057-program-arguments-and-environment.md).
