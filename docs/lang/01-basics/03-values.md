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
  starts an `Option`. Write `let v: Option[int32] = None` for a value that is
  filled in later. `let v = None` takes its type from the
  first later assignment; with none, it has no type to compile and is rejected.
  A name in a pattern has no later assignment, so `let (x, y) = (None, 1)` is
  error `E0300`; use `_` for that part, or give it an `Option` variable.
- A number widens without a cast where a wider type is declared, such as an
  `int32` variable assigned to an `int64` or `float64` binding. Use an explicit
  [cast](09-casts.md) for every narrower conversion.
- A numeric literal next to an operator takes the other operand's type when it
  fits, so `count + 1` stays `int64` for an `int64` count. See
  [operators](05-operators.md).
- The same holds beside the other arguments of a generic call, of `min` and `max`, and beside
  the other fields of a generic record: with a `float64` in `rate`, `min(0.1, rate)` compares two
  `float64` values, in any order. Of two literals, the floating one decides: `max(3, 2.5)` is a
  `float32`. A literal that does not fit is an error (`E0380`).
- A floating literal takes the floating type its use expects: the declared type
  of a binding, a parameter, a returned value, a field, or a collection element,
  or the target of a cast. `let x: float64 = -0.1`, `float64(0.1)`, and
  `let y: float64 = 0.1 * 3.0` keep `float64` precision. This holds for a sign,
  for arithmetic made only of literals (`float64(1 / 3)` too), and for the
  components of a `complex`. Where nothing expects a type, a floating literal is
  `float32`: after `let x = 0.1`, `float64(x)` widens the rounded value.
- A floating literal must fit its type. `print(1e300)` is an error, because the
  literal is a `float32`; write `float64(1e300)`. The largest values are accepted,
  `1.7976931348623157e308` for `float64`. Only the literal is checked: arithmetic
  that overflows gives infinity, so `3e38 * 10.0` prints `inf`.
- An integer literal also takes a narrower declared type when it fits, so
  `tiny(-128)` works for an `int8` parameter. This holds for arguments,
  returned values, defaults, fields, and collection elements. A `byte` also takes
  one from `0` to `255`, as in `let c: byte = 255`; another integer needs `byte(x)`.
- `char` is one Unicode scalar value. String loops bind `char`; use
  `int32(c)` or `int64(c)` for its code point. `byte(c)` traps when the code
  point is above `255`. See [casts](09-casts.md#characters).

## Optional values

`Option[T]` holds either a `T` or `None`. There is no `Some(...)` wrapper: a
plain `T` converts to `Option[T]` wherever one is expected, in a declaration,
an assignment, an argument, or a `return`.

```sigil
fn find(names: list[string], wanted: string) -> Option[int32]:
    let index: int32 = 0
    for name in names:
        if name == wanted:
            return index
        index += 1
    return None

fn main() -> None:
    let limit: Option[int32] = 3
    let found = find(['ana', 'bia'], 'bia')
    print(found ?? -1)
    print(limit is None)
    match found:
        position: int32 => print(`at {position}`)
        None => print('missing')
```

This prints `1`, `false`, and `at 1`. To read the value:

- `value ?? fallback` gives the value, or `fallback` for `None`.
- `value is None` and `value is not None` test for a value. After the test, the name
  [is the value](#test-for-none).
- `value == 3` compares without reading it first. It is false for `None`, and it does not
  change the type of the name.
- A `match` arm with a type pattern, such as `position: int32 =>`, binds the
  value; a `None =>` arm handles the empty case.
- `value?.member` calls a member only when the value is present. See
  [Operators](05-operators.md#optional-access-and-fallback).

An `Option[T]` does not convert back to `T`, so `let n: int32 = limit` is
rejected; test it first, or unwrap it with `??` or `match`. `print(limit)` writes the
value, or `None`.

### Test for None

Where a test has shown that a local name is not `None`, the name has the type of its value:

```sigil
fn title(folder: Option[Folder]) -> string:
    if folder is None:
        return 'nothing'
    return `the folder {folder.name}`          # a Folder from here on

fn between(low: Option[int32], high: Option[int32], number: int32) -> bool:
    return (low is None or number >= low) and (high is None or number <= high)
```

This works in the branches of an `if` and of `? :`, after an `if` that always leaves with
`return`, `break` or `continue`, on the right side of `and` and `or`, in a `loop` with the
test as its condition, in a `match` arm with the test as its guard, and after an `assert`. `!= None` is the same test.

An assignment to the name ends it for the code that can run after the assignment. The other
branches keep the type:

```sigil
fn label(start: Option[Folder], limit: int32) -> string:
    let folder = start
    if folder is None:
        return 'nothing'
    if folder.size > limit:
        folder := None                 # an Option[Folder] again
    else:
        return folder.name             # still a Folder
    return folder?.name ?? 'too big'   # an Option[Folder]: the first branch gets here
```

In a loop, an assignment counts for the whole body when the loop can run again after it.

It works for local names and parameters. For a field, give it a name first:

```sigil
let parent = folder.parent
if parent is not None:
    print(parent.name)
```

`let other = folder` after the test declares a `Folder`, which cannot be `None` later. Write
`let other: Option[Folder] = folder` when it has to be.
[`03b-optional-values.sl`](../../examples/01-basics/03b-optional-values.sl) runs these examples.

[Previous: Bindings](02-bindings.md) | [Basics](README.md) | Next: [Strings](04-strings.md)

Designed in: [SEP-003: Primitive Types](../../proposals/003-primitive-types.md), [SEP-031: Numeric Literal Separators](../../proposals/031-numeric-literal-separators.md).
