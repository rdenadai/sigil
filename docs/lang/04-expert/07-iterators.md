# Iterators and Lazy Pipelines

**Status: implemented.** Iterators support tuples, lists, sets, arrays, maps,
ranges, and strings. Lazy pipelines support `transform`, `filter`, `skip`,
`take`, `to_list`, `reduce`, and `each`. See [SEP-028](../../proposals/028-iterator-values-and-consumption.md)
and [SEP-029](../../proposals/029-lazy-pipeline-operations.md).

An iterator holds a position in a sequence. Use a lazy pipeline when you want
to assemble a series of operations and do only the work the consumer needs.

## See When a Pipeline Runs

```sigil
fn scale(value: int32) -> int32:
    print(`Scaling {value}`)
    return value * 10

fn main() -> Result[None, PipelineError]:
    let pipeline = range(1, 5) |> transform(scale) |> take(2)
    print('Pipeline ready')
    let values = try pipeline |> to_list()
    print(values)
    return Ok(None)
```

Run [`27-lazy-pipeline.sl`](../../examples/04-expert/27-lazy-pipeline.sl):

```text
Pipeline ready
Scaling 1
Scaling 2
[10, 20]
```

`transform` and `take` are adapters: they set up what happens on each request
for an item. The first line appears before either call to `scale` because the
pipeline has only been constructed. `to_list()` is a terminal operation that
pulls items until the pipeline stops. `take(2)` stops before requesting `3`
or `4`, so `scale` runs only twice and no intermediate list of four items is
needed.

## Stages

| Stage | Gives | Reads |
|---|---|---|
| `transform(f)` | `f(value)` for each value | one value at a time |
| `filter(test)` | the values for which `test` is true | one value at a time |
| `skip(n)` / `take(n)` | the values after the first `n` / only the first `n` | one value at a time |
| `to_list()` | `Result[list[T], PipelineError]` | everything |
| `reduce(start, f)` | `Result[A, PipelineError]`: `f(total, value)` repeated from `start` | everything |
| `each(f)` | `Result[None, PipelineError]`: calls `f` for each value | everything |

A source is a list, set, array, map, range, string, variadic tuple, another
iterator, or an object of a class with
[`iter(self) -> Iterator[T]`](../03-advanced/02-protocols.md#iteration). A string gives `char` values, and a map gives entries with `key` and
`value`:

```sigil
fn main() -> Result[None, PipelineError]:
    let ages: map[string, int32] = {'Ana': 31, 'Bia': 12, 'Caio': 40}
    let names = try (
        ages
        |> filter(lambda entry => entry.value >= 18)
        |> transform(lambda entry => entry.key)
        |> to_list()
    )
    print(names)
    let sum = try range(1, 5) |> reduce(0, lambda total, value => total + value)
    print(sum)
    return Ok(None)
```

This prints `[Ana, Caio]` and `10`. Run
[`27b-pipeline-stages.sl`](../../examples/04-expert/27b-pipeline-stages.sl) for
every stage. A lambda takes its parameter types from the source of the stage. The
first parameter of `reduce` has the type of the start value.

`next(iterator)` takes one value: `Ok` with the value, `Ok(None)` at the end, or
`Err`.

## Reuse a Source or Continue a Cursor

Iterators are shared, single-pass cursors. If two variables refer to one
iterator, consuming items through either variable advances the same cursor.
To read a collection from the beginning again, create a new iterator from the
collection, rather than assigning the old iterator to a new variable.
[`26-iterators.sl`](../../examples/04-expert/26-iterators.sl) shows `for`
consuming iterators made from a list and a range. `reversed(values)` is an iterator
that starts at the last element.

An `Iterator[int32]` can be passed where an `Iterator[int64]` is expected. Each
item is converted when it is requested, and both iterators share one position.

Changing a mutable collection during iteration can invalidate its iterator.
The next pull reports a `PipelineError` through `next`, `for`, or a terminal
such as `to_list()`. In the example above, `try` unwraps the collected list or
returns that error.

A `PipelineError` has a `code`, such as `source_mutated`, and a `message`. A function
that uses `for` over an iterator, or `try next(iterator)`, returns
`Result[..., PipelineError]`, or [`Result[..., Error]`](../03-advanced/02-protocols.md#errors-and-resources)
when it can fail in other ways too:

```sigil
import std.files.fs as fs

fn longest(path: string) -> Result[int64, Error]:
    let file = try fs.open(path)          # an IoError
    let size: int64 = 0
    for line in file.lines():             # a PipelineError
        size := max(size, len(line))
    return Ok(size)
```

A function that contains `yield` returns this same `Iterator[T]`; see
[Generators](08-generators.md).

See the [temperature series](../temperature-monitor.md#2-filter-a-series)
for a pipeline that uses `filter` to keep only the matching values.

[Previous: Async](02-async.md) | [Expert](README.md) | Next: [Generators](08-generators.md)

Designed in: [SEP-028: Iterator Values and Consumption](../../proposals/028-iterator-values-and-consumption.md), [SEP-029: Lazy Pipeline Operations](../../proposals/029-lazy-pipeline-operations.md).
