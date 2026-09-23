# Pipe Expressions

**Status: implemented.** See [SEP-011](../../proposals/011-pipe.md).

The pipe operator `|>` forwards the value on its left into the expression on
its right. A bare function receives the value as its first argument; `_` marks
an explicit insertion point.

```sigil
fn double(value: int32) -> int32:
    return value * 2

fn main() -> int32:
    return 20 |> double
```

Function calls and placeholder calls are also supported. See
[`10-pipe-operator.sl`](../../examples/02-intermediate/10-pipe-operator.sl)
and the lazy pipeline proposal for future consumption behavior.

## Forms

- `value |> function` passes `value` as the first argument.
- `value |> function(argument)` also inserts `value` as the first argument.
- `value |> function(_, argument)` places `value` at `_` instead.

Pipes are expressions, so each stage must produce a value accepted by the next
stage. They do not make a pipeline lazy by themselves; lazy adapters belong to
[SEP-029](../../proposals/029-lazy-pipeline-operations.md).

[Previous: Ranges](02-ranges.md) | [Intermediate](README.md) | Next: [Classes](04-classes.md)
