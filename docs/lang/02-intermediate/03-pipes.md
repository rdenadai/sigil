# Pipe Expressions

**Status: implemented.** See [SEP-011](../../proposals/011-pipe.md).

Use `|>` to read a sequence of transformations in the order they happen.
Each stage gets the value produced by the previous one.

```sigil
fn double(value: int32) -> int32:
    return value * 2

fn subtract(a: int32, b: int32) -> int32:
    return a - b

fn main() -> None:
    let n: int32 = 5 |> double |> double
    let m: int32 = 5 |> subtract(10)
    let total: int32 = 1 |> _ * 2 |> _ + 3
    let ordered: int32 = 10 |> _ - 1 |> _ * 2
    print(n)
    print(m)
    print(total)
    print(ordered)
```

Run [`10-pipe-operator.sl`](../../examples/02-intermediate/10-pipe-operator.sl).
It prints:

```text
20
-5
5
18
```

- `5 |> double |> double` is `double(double(5))`: the first call produces 10,
  and the second produces 20.
- `5 |> subtract(10)` is `subtract(5, 10)`: the piped value becomes the first
  argument, so the result is `-5`. Reversing the arguments would give `5`.
- `_` stands for the incoming value in a stage. In `10 |> _ - 1 |> _ * 2`,
  the second `_` is `9`, so the result is `18`.
- A stage can name a module function or a method. `9.0 |> math.sqrt` is
  `math.sqrt(9.0)`, and `x |> scale.apply(2)` is `scale.apply(x, 2)`.

A long chain goes in parentheses, with one stage per line:

```sigil
fn is_even(value: int32) -> bool:
    return value % 2 == 0

fn main() -> Result[None, PipelineError]:
    let evens = try (
        [1, 2, 3, 4]
        |> filter(is_even)
        |> to_list()
    )
    print(evens)
    return Ok(None)
```

This prints `[2, 4]`. `to_list` returns a `Result`, because reading a sequence can
fail. `try` takes the list out, or returns the error from `main`; see
[Result and `try`](../03-advanced/03-result.md).

The pipe forwards the whole value. It does not automatically call a function
on each element of a list. Use an adapter such as `transform` or `filter` for
that, as shown in the
[temperature series](../temperature-monitor.md#2-filter-a-series) and
[lazy pipelines](../04-expert/07-iterators.md).

[Previous: Ranges](02-ranges.md) | [Intermediate](README.md) | Next: [Classes](04-classes.md)

Designed in: [SEP-011: Pipe Operator](../../proposals/011-pipe.md).
