# Cast Expressions

**Status: implemented.** This covers supported primitive conversions. Casts use the
`type(value)` expression form; they are not ordinary prelude functions. See
[SEP-008](../../proposals/008-builtins.md) for the conversion contract and
[`08-builtins-and-casts.sl`](../../examples/01-basics/08-builtins-and-casts.sl)
for an executable example.

## Supported Targets

| Target | Notes |
|---|---|
| `int`, `int8`, `int32`, `int64` | Integer conversion; `int` aliases `int32`. |
| `float`, `float32`, `float64` | Floating-point conversion; `float` aliases `float32`. |
| `byte` | Unsigned value from `0` through `255`; invalid values trap. |
| `int32`, `int64`, `byte` from `char` | The Unicode code point; `byte` traps above `255`. |
| `bool` | Numeric zero and NaN are false; every other number is true. |
| `string` | Gives the text that `print` writes, for every value with a text; identity for strings. |
| `complex` | Builds a complex value from real and imaginary components. |

## Numeric Conversions

```sigil
fn main() -> None:
    let small: int32 = 42
    let wide: int64 = int64(small)
    let precise: float64 = float64(wide)
    let restored: int32 = int32(precise)
    print(wide)
    print(restored)
```

Integer widening preserves the signed value. Narrowing can lose information.
Floating-point to integer conversion truncates toward zero.

A number is widened without a cast when a wider type is expected: in an
assignment, an argument, a returned value, or a field. For example, an `int32`
variable can be passed to an `int64` or `float64` parameter. Collections follow
the same rule and are [copied](../02-intermediate/01-collections.md#conversion).
Every other numeric conversion needs an explicit cast, and so does a map key or a
set element when the wider type cannot hold every value of the narrower one.
Operators do not mix `int32` and `int64` operands, so cast one of them first.

A float literal inside a cast is read in the target's precision: `float64(0.1)`
and `complex(0.1, -1.0 / 3.0)` hold `float64` values, as `let x: float64 = 0.1`
does.

## Text and Boolean Conversions

```sigil
fn main() -> None:
    let number: int32 = int32('7')
    let enabled: bool = bool(1)
    let label: string = string(number)
    print(number)
    print(enabled)
    print(label)
```

Parsing invalid text is a runtime failure. Analyzer errors reject conversions
that are impossible from the source type. Numeric and boolean targets parse
text, for example `int32('7')`; `string(value)` formats a value to text.
A number that the target cannot hold is invalid text too: `float64('1e999')`
and `float64('1e-999')` stop the program, while `float64('5e-324')`, the
smallest `float64` above zero, is read. The decimal point is always `.`.
A float becomes the shortest text that reads back to the same value, as
`print` writes it; see [Built-in functions](08-builtins.md).
`bool(0)` and `bool` of NaN are false. Every other number is true.

## Characters

```sigil
fn main() -> None:
    let letter: char = c'é'
    let code: int32 = int32(letter)
    let small: byte = byte(letter)
    let text: string = string(letter)
    print(code)
    print(small)
    print(text)
```

`int32(c)` and `int64(c)` give the code point of a `char`. `byte(c)` gives the
same value and traps when the code point is above `255`. Other numeric targets,
such as `int8`, the float types, and `bool`, are rejected; convert to `int32`
first. `char(text)` accepts a string with exactly one scalar value. There is no
conversion from a number to `char`.

## Bytes and Complex Values

```sigil
fn main() -> None:
    let letter: byte = byte(65)
    let point: complex = complex(real=2, imag=3)
    print(letter)
    print(point)
```

Byte arithmetic promotes to `int32`. `complex(real=..., imag=...)` accepts the
named components in either order; an omitted component is zero. Complex values
can be added, subtracted, multiplied, divided, compared for equality, and
printed. Complex-to-real conversion is not implicit.

## Common Failures

- `byte(256)` traps because the value is outside the byte range, and so does
  `byte(c'€')`.
- Parsing invalid text, such as `int32('not a number')`, aborts at runtime, with the text and
  the position of the conversion. For text that can be wrong,
  [`int32.parse(text)`](../03-advanced/02-protocols.md#values-that-a-type-creates) gives a `Result`.
- A conversion target must be a supported type; arbitrary classes are not cast
  targets.

[Previous: Built-ins](08-builtins.md) | [Basics](README.md) | Next: [Intermediate](../02-intermediate/README.md)

Designed in: [SEP-008: Built-in Functions](../../proposals/008-builtins.md).
