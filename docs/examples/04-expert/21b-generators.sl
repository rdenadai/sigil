# Pure generators expose the single-pass Iterator[T] contract from SEP-028.
# Reserved design from SEP-041; not runnable yet.
fn counter(start: int32) -> Iterator[int32]:
    let current: int32 = start
    loop current < start + 3:
        yield current
        current := current + 1

fn repeat(values: list[int32]) -> Iterator[int32]:
    yield from values

fn main() -> Result[None, PipelineError]:
    for value in counter(10):
        print(value)
    for value in repeat([4, 5]):
        print(value)
    return Ok(None)
