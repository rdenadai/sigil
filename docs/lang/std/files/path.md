# `std.files.path`: Paths

**Status: implemented.**

`std.files.path` joins, splits, and compares paths as text. It never looks at the
disk, so it works in `async` code too.

```sigil
import std.files.path as path

fn main() -> None:
    for file in ['src/main.sl', 'docs/guide.md']:
        if path.matches(path.name(file), '*.sl'):
            print(path.join('build', path.with_extension(path.name(file), '.o')))
```

This prints `build/main.o`. Run
[`22c-paths-and-names.sl`](../../../examples/02-intermediate/22c-paths-and-names.sl)
for a program that uses paths with [`std.files.fs`](fs.md).

## Functions

```text
fn join(first: string, second: string) -> string
fn join_all(parts: list[string]) -> string
fn parts(path: string) -> list[string]
fn parent(path: string) -> string
fn name(path: string) -> string
fn stem(path: string) -> string
fn extension(path: string) -> string
fn with_extension(path: string, extension: string) -> string
fn normalize(path: string) -> string
fn relative(path: string, base: string) -> Option[string]
fn matches(name: string, pattern: string) -> bool
fn is_absolute(path: string) -> bool
fn absolute(path: string) -> Result[string, IoError]
```

| Call | Value |
|---|---|
| `path.join('a', 'b.txt')` | `'a/b.txt'`; an absolute second part drops the first |
| `path.join_all(['a', 'b', 'c'])` | `'a/b/c'` |
| `path.parts('/a/b')` | `['/', 'a', 'b']` |
| `path.parent('a/b.txt')` | `'a'`; `'.'` when there is none |
| `path.name('a/b.txt')` | `'b.txt'` |
| `path.stem('a/b.txt')`, `path.extension('a/b.txt')` | `'b'` and `'.txt'` |
| `path.with_extension('a/b.txt', '.md')` | `'a/b.md'`; `'md'` gets its dot too |
| `path.normalize('a/./b/../c')` | `'a/c'` |
| `path.relative('/a/b', '/a/c')` | `'../b'`, the way from the second path to the first; `None` when there is none |
| `path.matches('main.sl', '*.sl')` | `true`; one name against one part of a [`glob` pattern](fs.md#patterns-of-glob) |
| `path.is_absolute('/a')` | `true` |

## Errors

Only `absolute` can fail, because it asks the system for the current directory.
Its error is an [`IoError`](io.md#ioerror).

[Standard library](../README.md)

Designed in: [SEP-056: Files, Paths, and I/O Buffers](../../../proposals/056-files-and-io-buffers.md).
