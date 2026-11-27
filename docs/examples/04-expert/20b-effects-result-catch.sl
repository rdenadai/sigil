# Recover a performed Result inside an effectful function.

effect Choice:
    fn pick() -> Result[int32, string]:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    try:
        let picked: int32 = try perform Choice.pick()
        return Ok(picked + 1)
    catch _:
        return Ok(9)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick() => resume Ok(2)
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')

    let recovered: Result[int32, string] = handle choose():
        effect Choice.pick() => resume Err('unavailable')
    match recovered:
        Ok(value) => print(value)
        _ => print('unexpected')
