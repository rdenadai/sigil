# Built-in Functions

**Status: implemented.** See [SEP-008](../../proposals/008-builtins.md).

Built-ins provide common operations without imports. They are type checked like
ordinary calls and are available from every source file. Pass their arguments by
position: `min(a=1, b=2)` is an error.

A built-in can only be called. Its name alone, as in `let f = len` or
`transform(numbers, abs)`, is error `E0371`: write a lambda that calls it,
`transform(numbers, lambda n => abs(n))`. A stage of a pipe is a call, so
`names |> len` is allowed.

| Function | Signature | Behavior |
|---|---|---|
| `print(value)` | `(T) -> None` | Writes the value and a newline to stdout. See [What `print` accepts](#what-print-accepts). |
| `input()` | `() -> string` | Reads one line without its line ending; the end of input returns an empty string. See [Reading standard input](../02-intermediate/08-files.md#reading-standard-input). |
| `len(value)` | `(sized value) -> int64` | Counts the Unicode scalar values of a string, the elements of an array, list, set, map, or tuple, and the bytes of a `std.files.io` `Buffer`. A class takes part through a method `len(self) -> int64`. |
| `hash(value)` | `(T) -> int64` | A number that is equal for equal values. It can change between versions, so do not store it. Sets and maps use another one for the types of the language, with a secret of each run, so that nobody can send keys that make them slow. See [Equality and hashing](../03-advanced/02-protocols.md#equality-and-hashing). |
| `clone(value)` | `(T) -> T` | A copy that shares nothing that can change. A class takes part through a method `clone(self) -> Self`, which it can write or derive. See [Copies](../03-advanced/02-protocols.md#copies). |
| `reversed(value)` | `(T) -> Iterator[U]` | Reads a list, array, `tuple[T, ...]`, string, or range from its end. A class takes part through a method `reversed(self) -> Iterator[U]`. See [Iteration](../03-advanced/02-protocols.md#iteration). |
| `abs(value)` | `(numeric) -> numeric` | Preserves the numeric type. |
| `min(a, b)` / `max(a, b)` | `(T, T) -> T` | The smaller or larger of two values of one type: numbers, strings, characters, tuples of them, or objects [with `compare`](../03-advanced/02-protocols.md#order). The first when they have the same place. A number literal takes the type of the other value. |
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

`print` takes one value of almost any type:

| Value | Text |
|---|---|
| number, `bool`, `byte`, `string` | `5`, `true`, `65`, `abc` |
| array, list, set, map, tuple | `[a, b]`, `{a: 1}`, `(1, true)`; strings inside have no quotes |
| record | `Point { x: 1, y: 2 }` |
| `Option` | the value, or `None` |
| variable or field of type `None` | `None`; the result of a call that returns nothing is an error |
| `Result` | `Ok(1)`, `Err(not found)` |
| union | the value that it holds |
| class with `to_string(self) -> string` | what the method returns |
| any other class | its name, such as `Session` |
| protocol value | the text of the object or record that it holds |
| junction of numbers, `bool`, strings, or tuples of them | `any(1, 'x')` |

```sigil
record Point:
    x: int32
    y: int32

fn main() -> None:
    let start: Option[Point] = Point { x: 1, y: 2 }
    print(start)                     # Point { x: 1, y: 2 }
    let line = string([start, None]) # [Point { x: 1, y: 2 }, None]
    print(`{line}, {len(line)} characters`)
```

The same text comes from `string(value)`, from `` `{value}` ``, and from
`value.to_string()`. A method called on a junction runs on its members, so a
junction has only the first two.

An object has one text, whatever type the program sees it through. A `Dog` in a
variable of its base class `Animal` prints as a `Dog`. If its `to_string`
performs an effect, only code that knows it is a `Dog` can run that method, and
the others show the name `Dog`.

A `to_string` that changes the list, set, map or array that is being shown stops the
program: `cannot change a list while a method of its elements runs`.

Functions, iterators, ranges, tasks, and handles such as an
open file have no text: using one, also inside another value, is error E0307 or
E0300. The full program is
[`16e-text-of-values.sl`](../../examples/03-advanced/16e-text-of-values.sl). See
also [`08-builtins-and-casts.sl`](../../examples/01-basics/08-builtins-and-casts.sl)
and [`03-primitive-types.sl`](../../examples/01-basics/03-primitive-types.sl).

A float prints as the shortest decimal that reads back to the same value, the
rule of Python's `repr`. A `float32` is judged as a `float32`, so
`float32(0.1)` prints `0.1` while `float64(float32(0.1))` prints
`0.10000000149011612`. A whole number has no decimal point (`1`, `100000`),
the exponent form starts at `1e+06` unless more digits are needed (`1234567`),
and `0.0001` is followed by `1e-05`. Infinities print as `inf` and `-inf`,
NaN as `nan`, and negative zero as `-0`. A `complex` prints both parts this way,
as in `0.5-0.25i` and `1-0i`. The text is the same for `print`, `string(value)`,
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

Designed in: [SEP-008: Built-in Functions](../../proposals/008-builtins.md), [SEP-058: Core Protocols](../../proposals/058-core-protocols.md).
