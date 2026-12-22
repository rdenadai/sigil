# Built-in Functions

**Status: implemented.** See [SEP-008](../../proposals/008-builtins.md).

Built-ins provide common operations without imports. They are type checked like
ordinary calls and are available from every source file.

| Function | Signature | Behavior |
|---|---|---|
| `print(value)` | `(T) -> None` | Writes the value and a newline to stdout. Scalars, strings, collections, tuples, options, results, and records print in their literal form. |
| `input()` | `() -> string` | Reads one line; EOF returns an empty string. |
| `len(value)` | `(string or collection) -> int32` | Counts the Unicode scalar values of a string and the elements of an array, list, set, or map. |
| `abs(value)` | `(numeric) -> numeric` | Preserves the numeric type. |
| `min(a, b)` / `max(a, b)` | `(numeric, numeric) -> numeric` | Selects the smaller or larger same-typed numeric value. |
| `range(...)` | `range(stop)`, `range(start, stop[, step])` | Creates an integer range for iteration. |
| `assert(condition)` | `(bool) -> None` | Aborts when the condition is false, after printing the assertion's source text and location to stderr. |
| `assert_eq(actual, expected)` / `assert_ne(actual, expected)` | `(T, T) -> None` | Compares like `==` or `!=`; on failure prints the source text, location, and both values, then aborts. See [Testing](../02-intermediate/09-testing.md). |

Numeric and string conversions use type-call syntax such as `int(value)` or
`string(value)`. They are documented in [Cast expressions](09-casts.md), not
as additional built-ins. Invalid conversions are rejected by analysis when the
types are impossible and can abort at runtime when parsing input.

```sigil
fn main() -> None:
    let value: int32 = 42
    print(value)
    print(string(value))
```

`assert` is a statement and `range(...)` is an iterable-producing expression
used throughout the corpus. See [`08-builtins-and-casts.sl`](../../examples/01-basics/08-builtins-and-casts.sl),
[`03-primitive-types.sl`](../../examples/01-basics/03-primitive-types.sl),
[`09-ranges.sl`](../../examples/02-intermediate/09-ranges.sl), and the native
coverage in [`test_native_builtins.py`](../../../tests/e2e/test_native_builtins.py).

A float prints as the shortest decimal that reads back to the same value, the
rule of Python's `repr`. A `float32` is judged as a `float32`, so
`float32(0.1)` prints `0.1` while `float64(float32(0.1))` prints
`0.10000000149011612`. A whole number has no decimal point (`1`, `100000`),
the exponent form starts at `1e+06` unless more digits are needed (`1234567`),
and `0.0001` is followed by `1e-05`. Infinities print as `inf` and `-inf`,
NaN as `nan`, and negative zero as `-0`. A `complex` prints both parts this way,
as in `0.5-0.25i`. The text is the same for `print`, `string(value)`,
interpolation, collections, and junctions, and it always uses `.` whatever the
C locale is. Before this rule, floats printed with six significant digits, so
`1.0 / 3.0` as a `float64` printed `0.333333`; it now prints
`0.3333333333333333`.

String length counts Unicode scalar values, and embedded NUL values are
preserved. The lazy iterator functions `transform`, `filter`, and `to_list` are
also built in; see [Iterators and lazy pipelines](../04-expert/07-iterators.md)
and [SEP-029](../../proposals/029-lazy-pipeline-operations.md).

[Previous: Functions](07-functions.md) | [Basics](README.md) | Next: [Casts](09-casts.md)
