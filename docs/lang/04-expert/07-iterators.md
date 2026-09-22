# Iterators and Lazy Pipelines

**Status: partial.** Tuple-, list-, set-, and range-backed `Iterator[T]`, `iter`, `next`, and
iterator loops are implemented. See [SEP-028](../../proposals/028-iterator-values-and-consumption.md)
and [SEP-029](../../proposals/029-lazy-pipeline-operations.md).

The iterator design separates a collection from the act of consuming it.
Lazy pipeline operations transform values only when a consumer requests the
next item, avoiding intermediate collections for large or infinite sequences.

```sigil
# Proposed shape:
let result = values |> transform(double) |> filter(is_positive) |> to_list()
```

Tuple, list, set, and range iterators are single-pass values. Maps, strings,
lazy adapters, and mutation invalidation remain proposed behavior.

[Previous: Macros](06-macros.md) | [Expert](README.md) | [Language guide](../README.md)
