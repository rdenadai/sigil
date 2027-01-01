# Custom Numeric Literals

**Status: implemented.** See [SEP-020](../../proposals/020-custom-numeric-literals.md).

A numeric suffix turns a number into a value of your type. You declare the
suffix once, with the result type and an expression in which `$value` is the
number. The expression is expanded at each use, and it runs like any other
expression.

## Declaring a suffix

```sigil
record Meter:
    value: float64

literal m: Meter = Meter { value: $value }
literal s: float64 = $value

fn main() -> None:
    print(5m)
    print(1.5m)
    print(50s - 10s)
```

```text
Meter { value: 5 }
Meter { value: 1.5 }
40
```

A `literal` declaration goes at module level, in any position: a use can come
before it. The expression must contain `$value`, and may contain it more than
once. Suffixes have their own namespace, so `s` can also be a variable.

## Result types

The result can be a number, `bool`, `complex`, `char`, `string`, a tuple,
list, set, map, matrix, record, enum, `Option` or `Result`.

```sigil
enum Color:
    Red
    Green

literal big: bool = $value > 100
literal j: complex = complex(imag=$value)
literal twice: list[int32] = [$value, $value]
literal tag: tuple[int32, string] = ($value, `#{$value}`)
literal light: Color = $value > 0 ? Color.Green : Color.Red
literal port: Result[int32, string] = $value < 65536 ? Ok($value) : Err('not a port')
literal ch: char = char($value)

fn main() -> None:
    print(500big)
    print(2j)
    print(7twice)
    print(3tag)
    print(match 0light:
        Color.Red => 'stop'
        Color.Green => 'go')
    print(8080port)
    print(70000port)
    print(65ch)
```

```text
true
0+2i
[7, 7]
(3, #3)
stop
Ok(8080)
Err(not a port)
A
```

## What the expression can contain

Operators, comparisons, `? :`, `match`, casts, template strings, collection and
record literals, enum variants, methods of a value, constants and functions of
the module, and the built-ins `Ok`, `Err`, `abs`, `min`, `max`, `len`, `sum`,
`some`, `every`, `hash`, `clone` and `reversed`.

For anything else, such as a lambda or a function of an imported standard
module, write a function and call it:

```sigil
import std.numbers.math as math

fn root(x: float64) -> float64:
    return math.sqrt(x)

literal r: float64 = root($value)

fn main() -> None:
    print(81.0r)
```

```text
9
```

## The type of `$value`

`$value` has the type that the same number would have if you wrote it there. An
integer is an `int32`, or an `int64` when it is larger. It takes `int8`, `byte`
or `int64` where that type is expected. A number with a point or an exponent is
the floating type that the place expects, and `float32` elsewhere.

```sigil
fn double(x: int64) -> int64:
    return x * 2

literal wide: int64 = $value
literal octet: byte = $value
literal far: int64 = double($value)
literal precise: float64 = $value

fn main() -> None:
    print(5_000_000_000wide)
    print(255octet)
    print(3_000_000_000far)
    print(0.1precise)
```

```text
5000000000
255
6000000000
0.1
```

## Limits

The number must fit the type that receives it. The compiler reports the value
and the type:

```sigil
literal tiny: int8 = $value

fn main() -> None:
    print(300tiny)
```

```text
error[E0380]: Value 300 out of range for int8
```

A number above the `int64` range is always an error.

## Unary minus

A minus written directly before a suffixed literal is part of the number, so
the conversion receives a negative `$value`. Parentheses negate the result of
the conversion instead.

```sigil
literal n: int32 = $value * $value

fn main() -> None:
    print(-3n)
    print(- 3n)
    print(-(3n))
```

```text
9
9
-9
```

This is why `-128` can be written with an `int8` suffix.

## Where a suffixed literal can appear

Wherever an expression can, such as constants, default arguments, `comptime`,
`range` bounds and `match` patterns.

```sigil
literal k: int32 = $value * 1000

const LIMIT: int32 = 5k

fn describe(n: int32, small: int32 = 1k) -> string:
    return match n:
        5k => 'limit'
        -5k => 'negative limit'
        1k or 2k => 'small'
        _ => n < small ? 'tiny' : 'other'

fn main() -> None:
    print(LIMIT)
    print(comptime 2k + 1)
    print(describe(5000))
    print(describe(-5000))
    print(describe(2000))
    print(describe(7))
    print(sum(range(1k)))
```

```text
5000
2001
limit
negative limit
small
tiny
499500
```

A pattern compares the subject with the result of the conversion, which must be
a number, `bool`, `char`, `byte` or `string`. Like any literal pattern, it does
not cover the other values, so the `match` needs a `_` arm. The endpoints of a
range pattern (`1..=5`) must be plain integers. Use a guard instead, as in
`n if n >= 1k and n <= 2k => ...`.

## Export and import

A suffix is private to its module unless declared with `export literal`.
Import it by name: `import units` alone does not activate it. `as` renames the
spelling and changes nothing else. The conversion still reads the names of its
own module, including private ones.

```sigil
module units

record Meter:
    value: int32

const CENTIMETERS = 100

export literal m: Meter = Meter { value: $value * CENTIMETERS }
```

```sigil
from units import m as meters

fn main() -> None:
    print(3meters)
```

```text
Meter { value: 300 }
```

The first file is `units.sl` and the second is the program that imports it. A
conversion that calls a built-in such as `abs` cannot be used in a scope that
declares its own `abs`.

## Suffix names

A suffix starts with a letter and continues with letters, digits and `_`.

- `i` is taken: `10i` is an imaginary number.
- `e` followed by a digit is an exponent: `2e3` is 2000. Do not use `e`, or a
  name such as `e2`, as a suffix.
- After a hexadecimal number, the letters `a` to `f` are digits: `0x10d` is an
  integer, not 16 with the suffix `d`.

Numbers keep all their forms: `0xffk`, `0o17k`, `0b1010k`, `1_000k` and
`2.5e3k`. A `_` goes between two digits only, so `5_k` is an error.

## Errors

| Code | Cause |
|------|-------|
| `E0360` | the suffix is declared or imported twice |
| `E0361` | unknown suffix, or an unknown name in the conversion |
| `E0371` | `$value` outside a declaration, or `literal` inside a function |
| `E0376` | a suffixed literal as the endpoint of a range pattern |
| `E0379` | a conversion that expands into itself |
| `E0380` | the number does not fit its type |
| `E0383` | `i` as a suffix, no `$value`, an expression that cannot be expanded, or a pattern that cannot compare the result |

See the program
[`19-custom-numeric-literals.sl`](../../examples/03-advanced/19-custom-numeric-literals.sl).

[Previous: Junctions](04-junctions.md) | [Advanced](README.md) | Next: [Generics](06-generics.md)

Designed in: [SEP-020: Custom Numeric Literals](../../proposals/020-custom-numeric-literals.md).
