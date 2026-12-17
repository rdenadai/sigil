# Stage 2: Keep only the readings above the alert limit.

fn is_hot(temperature: int32) -> bool:
    return temperature > 28

fn main() -> Result[None, PipelineError]:
    let temperatures: list[int32] = [22, 29, 28, 34]
    let alerts = try temperatures |> filter(is_hot) |> to_list()
    print('Alerts:')
    print(alerts)
    return Ok(None)
