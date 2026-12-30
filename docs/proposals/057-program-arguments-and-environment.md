---
sep: 057
status: implemented
proposed: 2026-12-22
approved: 2026-12-22
implemented: 2026-12-22
superseded-by:
categories: [system]
depends-on: [042]
related: [044, 075]
---
# Program Arguments and Environment

> **Status:** implemented on Linux. macOS is best effort, and Windows waits for
> SEP-040.

**Guide:** [`std.system.env`](../lang/std/system/env.md). **Example:** [`22d-program-arguments.sl`](../examples/02-intermediate/22d-program-arguments.sl).

## Motivation

A Sigil program cannot read its command-line arguments or its environment
variables. A script that takes a file name, or a tool that reads its settings
from the environment, has no way to do it.

## Overview

```sigil
import std.system.env as env

fn main() -> None:
    for name in env.args():
        print(`hello, {name}`)
    print(env.get('LANG') ?? 'no LANG')
    print(env.vars().len())
```

```text
$ sigil run hello.sl -- Ana Bia
hello, Ana
hello, Bia
```

## `std.system.env`

| Function | Returns |
| --- | --- |
| `args()` | `list[string]`: the arguments after the program name, in order |
| `get(name: string)` | `Option[string]`: the value of the variable, or `None` when it is not set |
| `vars()` | `map[string, string]`: every variable, in a new map the caller owns |

- None of them carries the `Blocking` effect: they read the memory of the
  process, so async code calls them freely.
- Each call returns a new value. Changing the list or the map changes nothing
  else.
- Bytes that are not UTF-8, in an argument, a name, or a value, become U+FFFD,
  as for `input()`.
- `get` compares names byte for byte. An empty name, or one that contains `=`
  or a NUL, is never set, so `get` returns `None`.
- When the environment holds a name twice, `get` and `vars` both give the
  first value, as C `getenv` does. An entry without `=`, or with an empty
  name, is not in `vars`.
- An argument can be empty, and the list is empty when the program got none.
- Sigil cannot set or remove a variable. A program that needs another
  environment passes it to a child process (SEP-044).

## Passing arguments

| Command | Arguments the program gets |
| --- | --- |
| `sigil run file.sl -- a b` | `a`, `b` |
| `sigil file.sl a b` | `a`, `b` |
| `sigilc file.sl --run -- a b` | `a`, `b` |
| `./build/file a b` | `a`, `b` |

`sigil run` drops one leading `--`; a second `--` reaches the program.
`sigilc` takes everything after the first `--` as program arguments, and
refuses them without `--run`. So a `--` cannot end its options: a program file
whose name starts with `-` is given as a path, `sigilc ./-file.sl --run`.

Both a synchronous `main` and an `async main` see the same arguments. They are
in place before any module initializer runs, so a module can read them in a
top-level declaration. `sigil test` runs each test with no arguments.

A static library built with `--emit=staticlib` has no `main` of its own, so in
a C program that links it `args()` is empty. `get` and `vars` work there.

## Implementation notes

- A program whose module graph contains `std.system.env` gets
  `main(int argc, char **argv)`, which calls `sigil_env_start(argc, argv)`
  before the module initializers. Other programs keep `main()` unchanged.
- The natives live in `src/runtime/std/system/env.c`. It is linked only into programs
  that declare a `sigil_env_` symbol, and it needs neither libuv nor the
  file runtime.
- A native that returns an `Option` writes it through a pointer, as one that
  returns a `Result` does, since C has no type for the tag of an `Option`. A
  native that returns a map takes the type-ops descriptors of its keys and of
  its values.
- `vars()` reads the C `environ`, so `environ` is a reserved C symbol: an
  `extern 'C'` export cannot take its name.

## Not included

- Typed settings read from the environment (#215) build on `get` and `vars`.
- Parsing of options, `.env` files, and setting variables. Later,
  [SEP-075](075-settings.md) added `settings.load`, which reads `.env` from the current directory,
  and the environment wins over the file.
- The program name (`argv[0]`).

## See also

- SEP-039: `sigil run` and the `sigil` command.
- SEP-042: standard library modules.
- SEP-044: child processes, which take an environment of their own.

## Revision history

### Update — 2026-12-28

- Connected process arguments and environment access to child processes and settings.

### Update — 2026-12-30

- Linked the settings work that shipped later.
