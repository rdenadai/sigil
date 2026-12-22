# Built-in Functions

**Status: implemented.** See [SEP-008](../../proposals/008-builtins.md).

Built-ins provide common operations without imports. They are type checked like
ordinary calls and are available from every source file.

| Function | Signature | Behavior |
|---|---|---|
| `print(value)` | `(T) -> None` | Writes the value and a newline to stdout. See [What `print` accepts](#what-print-accepts). |
| `input()` | `() -> string` | Reads one line without its line ending; the end of input returns an empty string. See [Reading standard input](../02-intermediate/11-files.md#reading-standard-input). |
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

## What `print` accepts

`print` takes one value of these types:

- numbers (`int8`, `int32`, `int64`, `float32`, `float64`, `complex`), `byte`,
  `char`, `bool`, and `string`;
- arrays, lists, sets, maps, and tuples whose elements are printable;
- junctions such as `any(1, 2)`.

A collection prints its elements without quotes: `print(['a', 'b'])` writes
`[a, b]` and `print({'a': 1})` writes `{a: 1}`. Analysis rejects every other
type with E0307, including `None`, `Option[T]`, `Result[T, E]`, records, and
classes. Print what they hold instead: `print(found ?? 0)` for an option, a
`match` for a result, a field for a record, and `to_string()` for a class.

`assert` is a statement and `range(...)` is an iterable-producing expression
used throughout the corpus. See [`08-builtins-and-casts.sl`](../../examples/01-basics/08-builtins-and-casts.sl),
[`03-primitive-types.sl`](../../examples/01-basics/03-primitive-types.sl),
[`09-ranges.sl`](../../examples/02-intermediate/09-ranges.sl), and the native
coverage in [`test_native_builtins.py`](../../../tests/e2e/test_native_builtins.py).

String length counts Unicode scalar values, and embedded NUL values are
preserved. The lazy iterator functions `transform`, `filter`, and `to_list` are
also built in; see [Iterators and lazy pipelines](../04-expert/07-iterators.md)
and [SEP-029](../../proposals/029-lazy-pipeline-operations.md).

[Previous: Functions](07-functions.md) | [Basics](README.md) | Next: [Casts](09-casts.md)
