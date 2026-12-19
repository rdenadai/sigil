# Generators: a function that contains `yield` returns a lazy Iterator[T].

# The body starts on the first pull and pauses at each yield.
fn counter(start: int32) -> Iterator[int32]:
    let current: int32 = start
    loop current < start + 3:
        yield current
        current := current + 1

# `yield from` passes on every value of a source or of another iterator.
fn repeat(values: list[int32]) -> Iterator[int32]:
    yield from values
    yield from counter(100)

# A consumer that stops early releases the generator, which runs its cleanup.
fn lines(names: list[string]) -> Iterator[string]:
    try:
        for index, name in names:
            yield `{index}: {name}`
    finally:
        print('lines released')

fn main() -> Result[None, PipelineError]:
    for value in counter(10):
        print(value)
    for value in repeat([4, 5]):
        print(value)
    for line in lines(['Ana', 'Bia', 'Caio']):
        print(line)
        if line == '1: Bia':
            break
    # Generators are iterators, so lazy pipelines accept them.
    let squares = counter(1) |> transform(lambda value: int32 -> int32 => value * value)
    print(try to_list(squares))
    return Ok(None)
