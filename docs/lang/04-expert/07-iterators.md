# Iterators and Lazy Pipelines

**Status: proposed.** See [SEP-028](../../proposals/028-iterator-values-and-consumption.md)
and [SEP-029](../../proposals/029-lazy-pipeline-operations.md).

The iterator design separates a collection from the act of consuming it.
Lazy pipeline operations transform values only when a consumer requests the
next item, avoiding intermediate collections for large or infinite sequences.

```sigil
# Proposed shape:
let result = values |> transform(double) |> filter(is_positive) |> to_list()
```

These proposals build on the existing pipe operator but are not current
compiler behavior. Follow their status before relying on evaluation order or
ownership of an iterator.

[Previous: Macros](06-macros.md) | [Expert](README.md) | [Language guide](../README.md)
