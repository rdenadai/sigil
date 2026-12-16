# Iterators and Lazy Pipelines

**Status: implemented.** Iterators support tuples, lists, sets, arrays, maps,
ranges, and strings. Lazy pipelines support `transform`, `filter`, `skip`,
`take`, `to_list`, `reduce`, and `each`. See [SEP-028](../../proposals/028-iterator-values-and-consumption.md)
and [SEP-029](../../proposals/029-lazy-pipeline-operations.md).

The iterator design separates a collection from the act of consuming it.
Lazy pipeline operations transform values only when a consumer requests the
next item, avoiding intermediate collections for large or infinite sequences.

```sigil
fn double(value: int32) -> int32:
    return value * 2

fn is_positive(value: int32) -> bool:
    return value > 0

fn main() -> Result[None, PipelineError]:
    let result: list[int32] = try [1, 2, 3] |> transform(double) |> filter(is_positive) |> to_list()
    return Ok(None)
```

An `Iterator[int32]` can be passed where an `Iterator[int64]` is expected. Each
item is converted when it is requested, and both iterators share one position.

Iterators are shared, single-pass cursors. Mutable collection changes invalidate
their iterators with `PipelineError`; errors propagate through `next`, `for`,
and pipeline terminals. Future `yield` functions will return this same
`Iterator[T]`, as proposed by
[SEP-041](../../proposals/041-generators-and-yield.md); generator syntax is
not implemented.

[Previous: Macros](06-macros.md) | [Expert](README.md) | [Next: Generators](08-generators.md)
