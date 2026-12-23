# Program arguments and environment

**Status: implemented.** See
[SEP-057](../../proposals/057-program-arguments-and-environment.md).

`std.env` reads the arguments a program was started with and its environment
variables:

```sigil
import std.env as env

fn main() -> None:
    for name in env.args():
        print(`hello, {name}`)
    print(env.get('LANG') ?? 'no LANG')
```

| Function | Returns |
| --- | --- |
| `env.args()` | `list[string]`: the arguments after the program name |
| `env.get(name)` | `Option[string]`: the value of a variable, or `None` when it is not set |
| `env.vars()` | `map[string, string]`: a copy of every variable |

Pass the arguments after `--`:

```text
$ sigil run hello.sl -- Ana 'Bia Lima'
$ sigilc hello.sl --run -- Ana 'Bia Lima'
$ ./build/hello Ana 'Bia Lima'
```

`sigil run` drops one leading `--`, so `sigil run hello.sl -- -- -v` passes
`--` and `-v`. Synchronous and `async main` see the same arguments, already
when module initializers run. Tests run with no arguments.

Bytes that are not UTF-8 become U+FFFD. None of these functions blocks, so
async code can call them. Sigil cannot set a variable of its own program;
[`std.process`](../04-expert/10-processes.md) can give one to a program it starts.

Run [`22d-program-arguments.sl`](../../examples/02-intermediate/22d-program-arguments.sl)
for a complete program.

[Previous: Files](11-files.md) | [Intermediate](README.md) | Next: [Advanced](../03-advanced/README.md)

Designed in: [SEP-057: Program Arguments and Environment](../../proposals/057-program-arguments-and-environment.md).
