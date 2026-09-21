# Values and Primitive Types

**Status: partial.** See [SEP-003](../../proposals/003-primitive-types.md).

Sigil has typed integer and floating-point values, `byte`, `bool`, `string`,
`complex`, and `None`. Current integer types are `int8`, `int32`, and `int64`;
current floating-point types are `float32` and `float64`. `int` and `float` are
lexer aliases for `int32` and `float32`, usable in type annotations and
conversions. Do not assume that a type from another language, such as `uint32`,
exists in Sigil.

```sigil
fn main() -> None:
    let count: int32 = 42
    let ratio: float64 = 3.14
    let enabled: bool = true
    let letter: byte = b'A'
    let name: string = 'Sigil'
    let point: complex = 1 + 2i
    let missing: Option[int32] = None
```

Numeric literals may contain underscores for readability. Type conversion is
explicit where implicit conversion would lose information. See
[`03-primitive-types.sl`](../../examples/01-basics/03-primitive-types.sl).

## Rules and limits

- `byte` is an unsigned 8-bit value and traps when converted outside `0..255`.
- `None` is an optional value; annotate it as `Option[T]` when the type cannot
  be inferred.
- Numeric widths do not silently change during assignment. Use an explicit
  cast when converting between widths or between integer and float values.
- The design includes a Unicode `char` type, but the current compiler exposes
  byte-oriented string behavior instead. String loops currently bind `int8`;
  use `byte(value)` explicitly when an unsigned byte is required.

[Previous: Bindings](02-bindings.md) | [Basics](README.md) | Next: [Strings](04-strings.md)
