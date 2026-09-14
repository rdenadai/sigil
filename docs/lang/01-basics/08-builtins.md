# Built-in functions

> **Status:** analyzer, code generation, and runtime implemented for `print`,
> `len`, `abs`, `min`, `max`. `assert` and `range(...)` are deferred (see
> "Open items" below).

A small set of functions live in every Sigil program's prelude. They have no
declaration site and no import; they resolve through the analyzer's builtin
table and lower to runtime calls or LLVM intrinsics during code generation.

## Reference

| Builtin | Signature | Notes |
|---|---|---|
| `print(value)` | `(T) -> None` | Writes `value` followed by a newline to stdout. Dispatches per type: `i32`, `i64`, `f32`, `f64`, `bool`, `string`. |
| `len(value)` | `(string \| collection) -> int32` | Byte length for strings (via libc `strlen`); element count for `list`, `set`, and `map` (loaded from the runtime length field). |
| `abs(value)` | `(numeric) -> numeric` | Integer uses `llvm.abs.iN`; float uses `llvm.fabs.fN`. Preserves the argument type. |
| `min(a, b)` | `(T, T) -> T` | Integer uses `icmp + select`; float uses `llvm.minnum`. |
| `max(a, b)` | `(T, T) -> T` | Integer uses `icmp + select`; float uses `llvm.maxnum`. |

All five builtins are registered in the analyzer with `CALLABLE`
placeholders and bypass argument-binding so the codegen can dispatch on
the argument's actual type. The result type for `abs`, `min`, and `max`
is the first argument's type. `len` always returns `int32`.

## Examples

```sigil
fn main() -> None:
    # print covers every primitive the compiler knows about
    print(42)            # 42
    print('hello')       # hello
    print(true)          # true
    print(3.14)          # 3.14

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
```

## Open items

- `assert(condition)` is reserved by the lexer (`TokenKeyword.ASSERT`) but
  the parser does not dispatch it; adding it requires a parser rule for
  `assert_statement`.
- `range(stop)`, `range(start, stop)`, `range(start, stop, step)` are
  deferred until `FOR_STATEMENT` codegen lands. The `..` and `..=`
  range operators are already supported as expressions.
- `input(...)` is intentionally out of scope: parsing stdin needs a
  spec for end-of-line handling and how it interacts with `--check`.

## See also

- [Functions](07-functions.md) for user-defined functions and lambdas.
- [Primitive types](03-primitive-types.md) for the numeric types these
  builtins operate on.
- [Strings](05-strings.md) for how strings are stored and passed.
- [Collections](../02-intermediate/08-collections.md) for the
  collection methods (`append`, `len`, `get`) that live on the
  collection values rather than as standalone builtins.
