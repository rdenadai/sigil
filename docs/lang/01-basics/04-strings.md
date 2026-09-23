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

[Previous: Values](03-values.md) | [Basics](README.md) | Next: [Operators](05-operators.md)
