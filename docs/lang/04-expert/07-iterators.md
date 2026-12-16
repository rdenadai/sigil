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

## Reuse a Source or Continue a Cursor

Iterators are shared, single-pass cursors. If two variables refer to one
iterator, consuming items through either variable advances the same cursor.
To read a collection from the beginning again, create a new iterator from the
collection, rather than assigning the old iterator to a new variable.
[`26-iterators.sl`](../../examples/04-expert/26-iterators.sl) shows `for`
consuming iterators made from a list and a range.

An `Iterator[int32]` can be passed where an `Iterator[int64]` is expected. Each
item is converted when it is requested, and both iterators share one position.

Changing a mutable collection during iteration can invalidate its iterator.
The next pull reports a `PipelineError` through `next`, `for`, or a terminal
such as `to_list()`. In the example above, `try` unwraps the collected list or
returns that error.

Future `yield` functions will return this same `Iterator[T]`, as proposed by
[SEP-041](../../proposals/041-generators-and-yield.md); generator syntax is
not implemented.

See the [temperature series](../temperature-monitor.md#2-filter-a-series)
for a pipeline that uses `filter` to keep only the matching values.

[Previous: Macros](06-macros.md) | [Expert](README.md) | [Next: Generators](08-generators.md)
