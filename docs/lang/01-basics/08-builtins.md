# Built-in functions

> **Status:** analyzer, code generation, and runtime implemented for `print`,
> `input`, `len`, `abs`, `min`, `max`, the full cast surface (`int8/32/64`,
> `float32/64`, `byte`, `bool`, `string`), `assert`, and the `range()` builtin.
> The `for` loop is fully lowered for ranges, lists, sets, strings, and maps.
> Complex arithmetic (`+`, `-`, `*`, `/`, `==`, `!=`) is implemented. `print(complex)`
> formats as `real+imagi`. Builtins work transparently inside generic
> functions when called with concrete (specialized) argument types.

A small set of functions live in every Sigil program's prelude. They have no
declaration site and no import; they resolve through the analyzer's builtin
table and lower to runtime calls or LLVM intrinsics during code generation.

## Reference

| Builtin | Signature | Notes |
|---|---|---|
| `print(value)` | `(T) -> None` | Writes `value` followed by a newline to stdout. Dispatches per type: `i32`, `i64`, `f32`, `f64`, `bool`, `string`, `byte` (printed as i32), `complex` (formatted as `real+imagi`). |
| `input()` | `() -> string` | Reads one line from stdin, strips the trailing `\n` and `\r`, returns a heap-allocated `string`. EOF returns the empty string. |
| `len(value)` | `(string \| collection) -> int32` | Byte length for strings (via libc `strlen`); element count for `list`, `set`, and `map` (loaded from the runtime length field). |
| `abs(value)` | `(numeric) -> numeric` | Integer uses `llvm.abs.iN`; float uses `llvm.fabs.fN`. Preserves the argument type. |
| `min(a, b)` | `(T, T) -> T` | Integer uses `icmp + select`; float uses `llvm.minnum`. |
| `max(a, b)` | `(T, T) -> T` | Integer uses `icmp + select`; float uses `llvm.maxnum`. |
| `range(stop)` | `() -> range[int32]` | Builds `range {start=0, stop, step=1}`. |
| `range(start, stop)` | same | Builds `range {start, stop, step=1}`. |
| `range(start, stop, step)` | same | Builds `range {start, stop, step}`. Step can be negative for descending iteration. |

## Casts

Casts use the parser's `type(value)` syntax. They are not builtins; the
parser produces a `CAST_EXPRESSION` node that the codegen lowers via
`src/codegen/casts.py`. Every numeric, boolean, and string conversion
the codegen supports is a valid cast.

| Source → Target | Lowering |
|---|---|
| int N → int M | `trunc` / `sext` (sign-extend when widening) |
| int N → float M | `sitofp` |
| float → int | `fptosi` |
| float N → float M | `fptrunc` / `fpext` |
| string → int / float / bool | runtime parse via `sigil_parse_*_value`; aborts on invalid input |
| int / float / bool → string | runtime format via `sigil_format_*` |
| int / float → bool | compare to zero (`icmp` / `fcmp`) |
| string → string | identity (no runtime call) |
| complex(real, imag) | construct from two floats; stored as struct {double, double} |
| complex + / - / * / / | extracted from struct, computed field-by-field; division traps on zero denominator |
| complex == / != | both fields compared via fcmp |

`int(x)` and `float(x)` are type aliases for `int32(x)` and `float32(x)`
(respectively) and go through the same path. Invalid casts are rejected
at the analyzer level; invalid input is rejected at runtime via `abort`.

## Statements

### `assert <bool-expression>`

Conditional abort. If the condition is true, control flows to the next
statement. If false, prints `assertion failed: condition is false` to
stderr and aborts.

```sigil
fn main() -> None:
    let n: int32 = 5
    assert(n > 0)
    print(n)
```

### `for <iter> in <iterable>`

Loops over a range, collection, string, or map. Step direction for
`..` and `..=` is inferred from the bounds (`start <= stop` means
ascending). `range(stop)`, `range(start, stop)`, and
`range(start, stop, step)` cover the function form.

```sigil
fn main() -> None:
    for i in 0..3:
        print(i)
    for i in 3..0:           # descending: 3, 2, 1
        print(i)
    for i in range(5):
        print(i)
    for i in range(10, 0, 0 - 2):  # descending by 2
        print(i)
    for x in [10, 20, 30]:
        print(x)
    for i, x in [10, 20, 30]:    # index + value
        print(x)
    for k, v in {'a': 1, 'b': 2}: # key + value
        print(v)
    for c in 'abc':               # byte iteration (97, 98, 99)
        print(c)
```

## Examples

```sigil
fn main() -> None:
    # print covers every primitive the compiler knows about
    print(42)            # 42
    print('hello')       # hello
    print(true)          # true
    print(3.14)          # 3.14
    print(byte(65))      # 65

    # complex arithmetic
    let a: complex = complex(2.0, 3.0)
    let b: complex = complex(1.0, 4.0)
    print(a + b)         # 3+7i
    print(a * b)         # -10+11i

    # input reads one line from stdin
    print('name?')
    let name: string = input()
    print(name)

    # the typical 'read a number from stdin' pattern
    let raw: string = input()
    let n: int32 = int32(raw)
    print(n)

    # abs preserves the argument type
    print(abs(7))        # 7
    print(abs(2.5))      # 2.5

    # min and max pick from two same-typed values
    print(min(3, 7))     # 3
    print(max(3, 7))     # 7

    # len works on strings and collections
    print(len('hello'))                          # 5
    let xs: list[int32] = [1, 2, 3, 4, 5]
    print(len(xs))                               # 5
    let m: map[string, int32] = {'a': 1, 'b': 2}
    print(len(m))                                # 2

    # casts across types
    print(string(42))                            # 42
    print(string(true))                          # true
    print(int32('7'))                            # 7
    print(bool(0))                               # false
    print(int64(42))                             # 42

    # assert aborts when the condition is false
    let x: int32 = 5
    assert(x > 0)
```

## Open items

- Iterator protocol: there is no general `iter(x)` / `next(x)` for
  manual iteration. The for-loop emitter is the only consumer of
  iterables today. Custom iteration types would require a separate
  effort.
- `assert <condition>, <message>` — a custom message form is not yet
  parsed; today the runtime always reports "condition is false".
- Range struct is opaque and codegen-defined; programs cannot
  construct or pattern-match ranges directly.

## Casts

Casts use the parser's `type(value)` syntax. They are not builtins; the
parser produces a `CAST_EXPRESSION` node that the codegen lowers via
`src/codegen/casts.py`. Every numeric, boolean, and string conversion
the codegen supports is a valid cast.

| Source → Target | Lowering |
|---|---|
| int N → int M | `trunc` / `sext` (sign-extend when widening) |
| int N → float M | `sitofp` |
| float → int | `fptosi` |
| float N → float M | `fptrunc` / `fpext` |
| string → int / float / bool | runtime parse via `sigil_parse_*_value`; aborts on invalid input |
| int / float / bool → string | runtime format via `sigil_format_*` |
| int / float → bool | compare to zero (`icmp` / `fcmp`) |
| string → string | identity (no runtime call) |

`int(x)` and `float(x)` are type aliases for `int32(x)` and `float32(x)`
(respectively) and go through the same path. Invalid casts are rejected
at the analyzer level; invalid input is rejected at runtime via `abort`.

## Examples

```sigil
fn main() -> None:
    # print covers every primitive the compiler knows about
    print(42)            # 42
    print('hello')       # hello
    print(true)          # true
    print(3.14)          # 3.14

    # input reads one line from stdin
    print('what is your name?')
    let name: string = input()
    print(name)

    # the typical 'read a number from stdin' pattern
    let raw: string = input()
    let n: int32 = int32(raw)
    print(n)

    # abs preserves the argument type
    print(abs(7))        # 7
    print(abs(2.5))      # 2.5

    # min and max pick from two same-typed values
    print(min(3, 7))     # 3
    print(max(3, 7))     # 7

    # len works on strings and collections
    print(len('hello'))                          # 5
    let xs: list[int32] = [1, 2, 3, 4, 5]
    print(len(xs))                               # 5
    let m: map[string, int32] = {'a': 1, 'b': 2}
    print(len(m))                                # 2

    # casts across types
    print(string(42))                            # 42
    print(string(true))                          # true
    print(int32('7'))                            # 7
    print(bool(0))                               # false
    print(int64(42))                             # 42
```

## Open items

- `abs(x)` and `min/max(a,b)` lower their argument types via
  `_emit_builtin_*`. When the argument is a generic type parameter `T`,
  the codegen hits `Unsupported LLVM type: T` because `T` has no concrete
  LLVM representation. These cases work for concrete types and inside
  generic functions whose argument types get specialized before the
  builtin dispatch (e.g. `print(value)` in `fn show[T](v: T)` works when
  `show[int32]` is called), but builtins that consume the argument as a
  return value don't yet support the still-generic case. Fixing requires
  the codegen to specialize builtin call sites before dispatch.
- Iterator protocol: there is no general `iter(x)` / `next(x)` for
  manual iteration. The for-loop emitter is the only consumer of
  iterables today. Custom iteration types would require a separate
  effort.
- `assert <condition>, <message>` — a custom message form is not yet
  parsed; today the runtime always reports "condition is false".
- Range struct is opaque and codegen-defined; programs cannot
  construct or pattern-match ranges directly.

## See also

- [Functions](07-functions.md) for user-defined functions and lambdas.
- [Primitive types](03-primitive-types.md) for the numeric types these
  builtins operate on.
- [Strings](05-strings.md) for how strings are stored and passed.
- [Collections](../02-intermediate/08-collections.md) for the
  collection methods (`append`, `len`, `get`) that live on the
  collection values rather than as standalone builtins.
