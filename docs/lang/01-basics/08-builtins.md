# Built-in Functions

**Status: partial.** See [SEP-008](../../proposals/008-builtins.md).

Built-ins provide common operations without imports. They are type checked like
ordinary calls and are available from every source file.

| Function | Signature | Behavior |
|---|---|---|
| `print(value)` | `(T) -> None` | Writes supported scalar values and a newline to stdout; collections are not printable values. |
| `input()` | `() -> string` | Reads one line; EOF returns an empty string. |
| `len(value)` | `(string or collection) -> int32` | Counts current string bytes and elements in arrays, lists, sets, and maps. |
| `abs(value)` | `(numeric) -> numeric` | Preserves the numeric type. |
| `min(a, b)` / `max(a, b)` | `(numeric, numeric) -> numeric` | Selects the smaller or larger same-typed numeric value. |
| `range(...)` | `range(stop)`, `range(start, stop[, step])` | Creates an integer range for iteration. |
| `assert(condition)` | `(bool) -> None` | Aborts with a diagnostic when the condition is false. |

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

The language design intends Unicode scalar counting for strings. The current
runtime uses NUL-terminated byte storage, so do not rely on Unicode length or
NUL-safe strings yet. Lazy iterator functions such as `transform`, `filter`, and
`to_list` are future design, not current built-ins. They are documented in
[SEP-029](../../proposals/029-lazy-pipeline-operations.md).

[Previous: Functions](07-functions.md) | [Basics](README.md) | Next: [Casts](09-casts.md)
