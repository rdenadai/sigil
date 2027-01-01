# Linting Source Code

**Status: implemented.** See [SEP-036](../../proposals/036-linter.md).

`sigil lint` reports code that compiles but is probably a mistake: a variable
nothing reads, an import nothing uses, a statement that can never run, a name
that hides another, or a `match` arm that can never match.

```sh
sigil lint                       # lint every .sl file under the current folder
sigil lint app/ main.sl          # lint folders and files
sigil lint --fix app/            # also remove unused names from `from` imports
sigil lint --format=json main.sl # one diagnostics envelope, for editors
```

Folders include every `.sl` file below them, except in hidden folders and
symlinks. A file that does not compile is not linted: `sigil lint` prints its
compiler errors instead and exits 1.

## Rules

| Code | Rule | Reports |
|---|---|---|
| `L0001` | `unused-variable` | a `let`, `const`, loop variable, or pattern name that nothing reads |
| `L0002` | `unused-import` | an imported name the module never uses |
| `L0003` | `unreachable-code` | the first statement after `return`, `break`, or `continue` |
| `L0004` | `shadowed-variable` | a local that hides a local or parameter of an enclosing scope |
| `L0005` | `duplicate-match-arm` | an arm an earlier unguarded arm already matches |
| `L0006` | `unused-alias` | a [type alias](../02-intermediate/07-match.md#name-a-type) that nothing names |
| `L0201` | `pure-candidate` | a function or method that could be declared [`pure`](../04-expert/12-pure-functions.md); off by default |
| `L0401` | `comptime-candidate` | a call in a loop or in a module `const` that [`comptime`](../04-expert/18-comptime.md) could compute in the build |
| `L0501` | `sql-template` | a value inside a template for the SQL of [`std.data.sqlite`](../std/data/sqlite.md#values), where a `?` belongs |
| `L0502` | `reference-cycle` | two objects that a function makes refer to each other, so neither is ever freed; use a [`Weak`](../std/language/weak.md) |
| `L0503` | `unconditional-recursion` | every modeled path reaches a direct self call before returning. Check the [base case](../01-basics/07-functions.md#tail-recursion) |
| `L0504` | `print-in-server` | a module starts a server and uses `print`, whose text can wait in a buffer. Reported once per module; report with [`log`](../std/system/log.md#in-a-server) |

```sigil
fn total(values: list[int32]) -> int32:
    let count = len(values)      # L0001: nothing reads `count`
    let sum = 0
    for value in values:
        let sum = value          # L0004: hides the `sum` above
        print(sum)
    return sum
    print('done')                # L0003: never runs
```

A name that starts with `_` is never reported, so write `_` or `_name` for a
value you mean to ignore. Parameters and exported names are not checked.

## Choosing levels

Each rule is a warning, except `pure-candidate`, which is off. The `[lint]`
table of `sigil.toml` changes the level:

```toml
[package]
name = "demo"

[lint]
allow = ["shadowed-variable"]   # never report
warn = ["pure-candidate"]       # turn on
deny = ["unused-import"]        # report as an error
```

Warnings exit 0. A denied finding exits 1, so CI can use `sigil lint` as a
gate. A misspelled rule name is an error that points at it in `sigil.toml`.

## Suppressing one finding

A comment alone on a line allows rules on the next line; a comment after code
allows them on its own line:

```sigil
# sigil-lint: allow(unused-variable)
let reserved = 0
let spare = 1  # sigil-lint: allow(unused-variable) kept for the next release
```

## Fixes

`--fix` removes unused names from a `from` import that still keeps a used
name, and leaves the rest of the file byte for byte. It never removes a whole
import, because imports run module initialization in order. It also writes
`comptime` before the calls that `comptime-candidate` reports.

```sigil
from util import double, triple   # `triple` is unused
```

becomes `from util import double`.

## Editors

`sigil check` and `sigilc --check` never report lint findings. An editor runs
`sigil lint --format=json <file>`, which prints the same `sigilc.diagnostics/1`
envelope with `"stage": "lint"`, the `L` code in `code`, and the rule name in
`rule`.

[Tools](README.md)

Designed in: [SEP-036: Built-in Linter](../../proposals/036-linter.md), [SEP-124: Automatic Tail Recursion Elimination](../../proposals/124-automatic-tail-recursion-elimination.md).
