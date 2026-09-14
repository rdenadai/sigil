# Built-in functions

> **Status:** analyzer, code generation, and runtime implemented for `print`,
> `input`, `len`, `abs`, `min`, `max`, plus the full cast surface (`int8/32/64`,
> `float32/64`, `byte`, `bool`, `string`). `assert` and `range(...)` are
> deferred (see "Open items" below).

A small set of functions live in every Sigil program's prelude. They have no
declaration site and no import; they resolve through the analyzer's builtin
table and lower to runtime calls or LLVM intrinsics during code generation.

## Reference

| Builtin | Signature | Notes |
|---|---|---|
| `print(value)` | `(T) -> None` | Writes `value` followed by a newline to stdout. Dispatches per type: `i32`, `i64`, `f32`, `f64`, `bool`, `string`. |
| `input()` | `() -> string` | Reads one line from stdin, strips the trailing `\n` and `\r`, returns a heap-allocated `string`. EOF returns the empty string. |
| `len(value)` | `(string \| collection) -> int32` | Byte length for strings (via libc `strlen`); element count for `list`, `set`, and `map` (loaded from the runtime length field). |
| `abs(value)` | `(numeric) -> numeric` | Integer uses `llvm.abs.iN`; float uses `llvm.fabs.fN`. Preserves the argument type. |
| `min(a, b)` | `(T, T) -> T` | Integer uses `icmp + select`; float uses `llvm.minnum`. |
| `max(a, b)` | `(T, T) -> T` | Integer uses `icmp + select`; float uses `llvm.maxnum`. |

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

- `assert(condition)` is reserved by the lexer (`TokenKeyword.ASSERT`) but
  the parser does not dispatch it; adding it requires a parser rule for
  `assert_statement`.
- `range(stop)`, `range(start, stop)`, `range(start, stop, step)` are
  deferred until `FOR_STATEMENT` codegen lands. The `..` and `..=`
  range operators are already supported as expressions.
- `complex(x)` and `byte(x)` casts are recognized by the parser and
  analyzer, but the underlying type lowerings (`_llvm_type("byte")`,
  complex arithmetic) are not implemented. The cast itself fails at
  codegen for these cases today.

## See also

- [Functions](07-functions.md) for user-defined functions and lambdas.
- [Primitive types](03-primitive-types.md) for the numeric types these
  builtins operate on.
- [Strings](05-strings.md) for how strings are stored and passed.
- [Collections](../02-intermediate/08-collections.md) for the
  collection methods (`append`, `len`, `get`) that live on the
  collection values rather than as standalone builtins.
