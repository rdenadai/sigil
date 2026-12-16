# Strings and Interpolation

**Status: implemented.** See [SEP-005](../../proposals/005-strings.md).

Single-quoted literals create strings. Bytes use a `b` prefix. Character
literals use `c'...'`. Backtick templates interpolate expressions with `{...}`.
Strings are UTF-8 text; `len` and iteration use Unicode scalar values.

## Runtime Behavior

Strings preserve embedded NUL values. `len(string)` counts Unicode scalar
values, iteration yields `char`, and invalid UTF-8 read by `input()` is replaced
with `U+FFFD`.

```sigil
fn main() -> None:
    let name: string = 'Ada'
    let greeting: string = `hello, {name}`
    print(greeting)
```

The template example is represented by
[`05-strings-and-interpolation.sl`](../../examples/01-basics/05-strings-and-interpolation.sl),
which is covered by the native example suite. Consult the SEP for escaping,
Unicode, and byte conversion semantics.

Use ordinary quoted strings when interpolation is not needed. Interpolated
templates evaluate the expression between braces and convert its value for
display. The linked corpus file is the source of truth for current support.

## Methods

**Status: implemented.** See [SEP-005](../../proposals/005-strings.md#operations).

| To | Use |
|---|---|
| Search | `contains(text)`, `starts_with(text)`, `ends_with(text)`, `find(text)` |
| Take apart and put together | `split(separator)`, `join(parts)` |
| Make a changed copy | `replace(old, new)`, `trim()` |

Strings never change, so `replace` and `trim` return a new string. `find` returns
an `Option`: the position in characters, or `None` when the text does not occur.

```sigil
fn main() -> None:
    let line: string = ' ana, bia '
    let names: list[string] = line.trim().split(', ')
    let dash: string = '-'
    print(dash.join(names))
    print(line.find('bia') ?? -1)
```

This prints `ana-bia` and `6`. `join` is a method of the separator. Give the
separator a name first, because a method cannot follow a literal directly. Calls
to `split` and `replace` with an empty separator or an empty `old` stop the
program. See
[`05b-string-methods.sl`](../../examples/01-basics/05b-string-methods.sl).

[Previous: Values](03-values.md) | [Basics](README.md) | Next: [Operators](05-operators.md)
