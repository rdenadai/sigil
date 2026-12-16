# Construct a pipeline, then consume only its first two results.

fn scale(value: int32) -> int32:
    print(`Scaling {value}`)
    return value * 10

fn main() -> Result[None, PipelineError]:
    let pipeline = range(1, 5) |> transform(scale) |> take(2)
    print('Pipeline ready')
    let values = try pipeline |> to_list()
    print(values)
    return Ok(None)
