# Formatting Source Code

**Status: implemented.** See [SEP-035](../../proposals/035-formatter.md).

`sigil fmt` rewrites Sigil files in one fixed style. It has no options for the
style itself.

```sh
sigil fmt                      # format every .sl file under the current folder
sigil fmt app/ main.sl         # format folders and files
sigil fmt --check app/         # list files that would change; exit 1 if any
sigil fmt --diff main.sl       # print the changes as a unified diff
cat main.sl | sigil fmt --stdin
```

`--check` and `--diff` write nothing, so CI can use them as a gate. Folders
include every `.sl` file below them, except in hidden folders and symlinks.

## What it changes

- Indentation becomes four spaces per level.
- Binary operators get one space on each side: `a + b`, `x == y`, `-> int32`.
  A prefix minus stays attached: `f(-1)`, `return -x`.
- Commas and colons get one space after and none before: `f(a, b)`,
  `let x: int32`, `{a: 1}`.
- Calls and members lose inner spaces: `print (m . size( ))` becomes
  `print(m.size())`.
- Lines inside brackets keep their relative depth, and none starts left of its
  statement.
- A trailing comment sits two spaces after the code.
- Runs of blank lines shrink to two at the top level and one inside a block.
- Trailing whitespace goes away, and the file ends with one newline.

It keeps `=` inside brackets as written, so `f(name=1)` stays. Other spacing it
has no rule for, such as `0..=3`, keeps its style. String literals and
templates, comment text, and the order of imports never change, and the
formatter does not wrap long lines.

```sigil
fn add( a :int32 ,b: int32 )->int32 :
  let total:int32=a+b   # sum
  return total
```

becomes

```sigil
fn add(a: int32, b: int32) -> int32:
    let total: int32 = a + b  # sum
    return total
```

## Safety

A file with a syntax error is reported and left unchanged. Before writing, the
formatter checks that the new text has the same tokens and comments as the old
one, so formatting never changes what a program means.

## Opting out

Lines between two comment-only markers keep their spacing. They are only
re-indented to match their block:

```sigil
# sigil-fmt: off
let weights   =   [10,  200,  3]
# sigil-fmt: on
```

## Editors

`sigil fmt --stdin` writes the formatted source to stdout. With
`--format=json`, a syntax error is printed as the `sigilc.diagnostics/1`
envelope instead, and the command exits 1.

[Tools](README.md)

Designed in: [SEP-035: Built-in Formatter](../../proposals/035-formatter.md).
