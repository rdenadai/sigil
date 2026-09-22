# Iterator sources currently implemented by SEP-028.
fn main() -> Result[None, PipelineError]:
    let values: list[int32] = [1, 2]
    for value in iter(values):
        print(value)
    for value in iter(range(2, 4)):
        print(value)
    return Ok(None)
