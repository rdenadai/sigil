# Strings and Interpolation

**Status: partial.** See [SEP-005](../../proposals/005-strings.md).

Single-quoted literals create strings. Bytes use a `b` prefix. Backtick
templates interpolate expressions with `{...}`. Basic string values are
supported throughout the frontend; template lowering is still incomplete.

## Current Runtime Limits

The language design treats strings as UTF-8 text with Unicode scalar-value
length. The current runtime still uses NUL-terminated byte storage for several
operations: `len(string)` counts bytes, string iteration yields byte values,
and an embedded NUL ends C-style operations. Iteration currently yields `int8`
byte values; convert explicitly with `byte(value)` when needed. Unicode scalar iteration and
NUL-safe length are planned behavior, not a current guarantee.

```sigil
fn main() -> None:
    let name: string = 'Ada'
    let greeting: string = `hello, {name}`
    print(greeting)
```

The template example is represented by
[`05-strings-and-interpolation.sl`](../../examples/01-basics/05-strings-and-interpolation.sl),
which currently remains a code-generation xfail. Consult the SEP for escaping,
Unicode, and byte conversion semantics.

Use ordinary quoted strings when interpolation is not needed. Interpolated
templates evaluate the expression between braces and convert its value for
display. The template surface is documented here for the language direction;
the linked corpus file is the source of truth for current support.

[Previous: Values](03-values.md) | [Basics](README.md) | Next: [Operators](05-operators.md)
