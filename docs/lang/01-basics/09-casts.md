# Cast Expressions

**Status: implemented.** This covers supported primitive conversions. Casts use the
`type(value)` expression form; they are not ordinary prelude functions. See
[SEP-008](../../proposals/008-builtins.md) for the conversion contract and
[`08-builtins-and-casts.sl`](../../examples/01-basics/08-builtins-and-casts.sl)
and [`08b-collection-builtins.sl`](../../examples/01-basics/08b-collection-builtins.sl)
for executable examples.

The checked narrowing, numbers from a `bool`, `char` from a number and `complex` from a text are in the compiler
written in Sigil only. The Python reference does not have them.

## Supported Targets

| Target | Notes |
|---|---|
| `int`, `int8`, `int32`, `int64` | Integer conversion; `int` aliases `int32`. |
| `float`, `float32`, `float64` | Floating-point conversion; `float` aliases `float32`. |
| `byte` | Unsigned value from `0` through `255`; invalid values trap. |
| `int32`, `int64`, `byte` from `char` | The Unicode code point; `byte` traps above `255`. |
| a number from `bool` | `true` is `1`, `false` is `0`. |
| `char` | The character of a code point, from an integer or a `byte`; or a string with one character. |
| `bool` | Numeric zero and NaN are false; every other number is true. |
| `string` | Gives the text that `print` writes, for every value with a text; identity for strings. |
| `complex` | Builds a complex value from real and imaginary components, or reads it from a text. |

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

Integer widening preserves the signed value. Narrowing keeps the value too: a value that the target cannot
hold stops the program, as `byte(-1)` does. `int8(300)`, `int32(wide)` above the range of `int32` and
`int8(byte(200))` fail with `the value does not fit int8` or `int32`. To keep only the low bits, say so first:
`int8(((x & 255) ^ 128) - 128)` wraps to `int8`, and `byte(x & 255)` keeps the low byte.
Floating-point to integer conversion truncates toward zero, and stops the program outside the range of the target.

A number is widened without a cast when a wider type is expected: in an
assignment, an argument, a returned value, or a field. For example, an `int32`
variable can be passed to an `int64` or `float64` parameter. Collections follow
the same rule and are [copied](../02-intermediate/01-collections.md#conversion).
Every other numeric conversion needs an explicit cast, and so does a map key or a
set element when the wider type cannot hold every value of the narrower one.
Operators do not mix `int32` and `int64` operands, so cast one of them first.

Two of the widenings without a cast can round. `float32` holds every integer up to 2^24 (16,777,216) exactly,
and `float64` up to 2^53, so an `int32` that becomes a `float32`, or an `int64` that becomes a `float64`, can
change to the nearest value:

```sigil
fn main() -> None:
    let count: int32 = 16777217
    let scaled: float32 = count
    print(scaled)    # 1.6777216e+07
```

Use `float64(count)` where an `int32` must stay exact.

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
first. `char(text)` accepts a string with exactly one scalar value.

`char(n)` gives the character of a code point, for an `int8`, `int32`, `int64` or `byte`. A number that is no
Unicode scalar value (negative, above `0x10FFFF`, or a surrogate from `0xD800` to `0xDFFF`) stops the program.

```sigil
fn main() -> None:
    print(char(233), char(int64(128512)))   # é and an emoji
```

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

`complex(text)` reads the text that `print` writes for a complex, such as `1+2i`, `-0.5-3i` or `inf+nani`: the
real part, the sign and the imaginary part with its `i`. Both parts are required. Other text stops the program.
`complex.parse(text)` gives a `Result` instead.

```sigil
fn main() -> None:
    print(complex('1+2i'), complex.parse('3'))   # 1+2i Err(cannot parse '3' as complex)
```

## Parsing and Matrices

`int32.parse(text)`, and `parse` of the other [primitive types](../03-advanced/02-protocols.md#values-that-a-type-creates),
accept what the conversion accepts and give an `Err` where the conversion stops the program. A cast does not apply
to a whole matrix: [`m.convert[T]()`](../02-intermediate/11-matrices.md) gives a matrix with another element type.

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
