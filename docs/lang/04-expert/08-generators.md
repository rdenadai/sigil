# Generators and Yield

**Availability: reserved.** [SEP-041](../../proposals/041-generators-and-yield.md)
proposes synchronous generators returning the implemented `Iterator[T]`
contract from SEP-028. `yield` and `yield from` are not parsed or executable.

```sigil
fn counter(start: int32) -> Iterator[int32]:
    yield start
    yield from range(start + 1, start + 3)
```

Calling a generator will create a cold, shared, single-pass iterator. Pulling
with `next` or `for` advances it until the next yield; dropping it must release
suspended values. This is separate from `Task[T]`, `async`, and the libuv
executor. The first design rejects user effects and `Blocking` helpers on
pull, but still permits synchronous `print()`. The proposed behavior is
covered by the reserved example
[`21b-generators.sl`](../../examples/04-expert/21b-generators.sl).

[Previous: Iterators](07-iterators.md) | [Expert](README.md) | [Language guide](../README.md)
