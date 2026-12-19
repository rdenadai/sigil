# Values and Primitive Types

**Status: implemented.** See [SEP-003](../../proposals/003-primitive-types.md).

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

Numeric literals may contain underscores between digits for readability,
including decimal exponents and base-prefixed integers such as `0xFF_FF`.
Separators cannot touch prefixes, decimal points, or exponent markers. See
[SEP-031](../../proposals/031-numeric-literal-separators.md) for the full
literal grammar. Type conversion is explicit where implicit conversion would
lose information. See
[`03-primitive-types.sl`](../../examples/01-basics/03-primitive-types.sl).

## Rules and limits

- `byte` is an unsigned 8-bit value and traps when converted outside `0..255`.
- `None` is an optional value; annotate it as `Option[T]` when the type cannot
  be inferred. A binding annotated `None`, such as `let done: None = print(1)`,
  holds the `None` value itself. Tuples, globals, and closures can hold it too.
  `let done = print(1)` infers the same `None` type; only a bare `None` literal
  starts an `Option`. This is a behavior change: `let v = nothing()` followed
  by `v := 5` was accepted before, because `v` was an `Option`. It is now
  rejected, because `v` has type `None`. Write `let v: Option[int32] = None`
  for a value that is filled in later. `let v = None` with no later
  assignment has no type to compile and is rejected.
- A number widens without a cast where a wider type is declared, such as an
  `int32` variable assigned to an `int64` or `float64` binding. Use an explicit
  [cast](09-casts.md) for every narrower conversion.
- A numeric literal next to an operator takes the other operand's type when it
  fits, so `count + 1` stays `int64` for an `int64` count. See
  [operators](05-operators.md).
- A floating literal takes the declared floating type, so `let x: float64 =
  -0.1` and `let y: float64 = 0.1 * 3.0` keep `float64` precision. This holds
  for a sign and for arithmetic made only of literals. Without a declared type,
  a floating literal is `float32`.
- An integer literal also takes a narrower declared type when it fits, so
  `tiny(-128)` works for an `int8` parameter. This holds for arguments,
  returned values, defaults, fields, and collection elements. `byte` takes only
  byte literals.
- `char` is one Unicode scalar value. String loops bind `char`; use
  `int32(c)` or `int64(c)` for its code point. `byte(c)` traps when the code
  point is above `255`. See [casts](09-casts.md#characters).

[Previous: Bindings](02-bindings.md) | [Basics](README.md) | Next: [Strings](04-strings.md)
