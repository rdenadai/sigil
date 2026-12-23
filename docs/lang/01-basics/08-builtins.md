# Built-in Functions

**Status: implemented.** See [SEP-008](../../proposals/008-builtins.md).

Built-ins provide common operations without imports. They are type checked like
ordinary calls and are available from every source file.

| Function | Signature | Behavior |
|---|---|---|
| `print(value)` | `(T) -> None` | Writes the value and a newline to stdout. See [What `print` accepts](#what-print-accepts). |
| `input()` | `() -> string` | Reads one line without its line ending; the end of input returns an empty string. See [Reading standard input](../02-intermediate/08-files.md#reading-standard-input). |
| `len(value)` | `(sized value) -> int64` | Counts the Unicode scalar values of a string, the elements of an array, list, set, map, or tuple, and the bytes of a `std.io` `Buffer`. A class takes part through a method `len(self) -> int64`. |
| `abs(value)` | `(numeric) -> numeric` | Preserves the numeric type. |
| `min(a, b)` / `max(a, b)` | `(numeric, numeric) -> numeric` | Selects the smaller or larger same-typed numeric value. |
| `range(...)` | `range(stop)`, `range(start, stop[, step])` | Creates an integer range for iteration. Arguments are `int32` or `int64`; one `int64` argument makes an `int64` range. |
| `assert(condition)` | `(bool) -> None` | Aborts when the condition is false, after printing the assertion's source text and location to stderr. |
| `assert_eq(actual, expected)` / `assert_ne(actual, expected)` | `(T, T) -> None` | Compares like `==` or `!=`; on failure prints the source text, location, and both values, then aborts. See [Testing](../02-intermediate/09-testing.md). |
| `iter(source)` / `next(iterator)` | `(source) -> Iterator[T]`, `(Iterator[T]) -> Result[Option[T], PipelineError]` | Read a sequence one value at a time. See [Iterators](../04-expert/07-iterators.md). |
| `transform`, `filter`, `skip`, `take`, `to_list`, `reduce`, `each` | | The stages of a lazy pipeline. See [Lazy pipelines](../04-expert/07-iterators.md#stages). |
| `assert_matches(value, pattern)` | `(T, pattern) -> None` | Checks a value against a `match` pattern. See [Testing](../02-intermediate/09-testing.md#assertions). |
| `spawn(task)` / `cancel(task)` | `(Task[T]) -> Task[T]`, `(Task[T]) -> None` | Start or stop a Task. See [Async](../04-expert/02-async.md). |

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

A float prints as the shortest decimal that reads back to the same value, the
rule of Python's `repr`. A `float32` is judged as a `float32`, so
`float32(0.1)` prints `0.1` while `float64(float32(0.1))` prints
`0.10000000149011612`. A whole number has no decimal point (`1`, `100000`),
the exponent form starts at `1e+06` unless more digits are needed (`1234567`),
and `0.0001` is followed by `1e-05`. Infinities print as `inf` and `-inf`,
NaN as `nan`, and negative zero as `-0`. A `complex` prints both parts this way,
as in `0.5-0.25i`. The text is the same for `print`, `string(value)`,
interpolation, collections, and junctions, and it always uses `.` whatever the
C locale is.

## `len`

`len(value)` works like Python's `len`: every value that has a length accepts
it, and the result is always `int64`, the same type as the `len()` members of
strings and collections. A class (or a protocol) gives its values a length by
declaring a method `len(self) -> int64`; `len(value)` then calls that method.

```sigil
class Shelf:
    books: list[string]

    fn new(books: list[string]) -> Shelf:
        self.books = books
        return self

    pub fn len(self) -> int64:
        return self.books.len()

fn main() -> None:
    let count: int64 = len(Shelf(['Dune', 'Emma']))
    print(count + len('abc') + 'abc'.len())
```

A value with no length, such as an `int32` or a class without a `len` method,
is rejected at compile time with `E0307`. So is a `len` method with another
signature.

An `int64` does not fit an `int32` variable by itself: write
`let count: int32 = int32(len(values))` when you need one. A literal next to it
needs nothing, as in `len(values) - 1`. `range` accepts `int64` too, so
`for i in range(len(values))` works.

Records cannot declare methods, so they have no length. String length counts
Unicode scalar values, and embedded NUL values are preserved.

[Previous: Functions](07-functions.md) | [Basics](README.md) | Next: [Casts](09-casts.md)

Designed in: [SEP-008: Built-in Functions](../../proposals/008-builtins.md).
