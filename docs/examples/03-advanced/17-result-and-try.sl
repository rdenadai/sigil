# Result and try

# `Result` carries either a success value or an error value.
type Result[T, E] =
    | Ok(value: T)
    | Err(error: E)

# `try expr` propagates the failure of a `Result`-returning call.
fn parse(value: string) -> Result[int32, string]:
    return Ok(0)

# `try expr` short-circuits on `Err` and unwraps `Ok`.
fn compute(input: string) -> Result[int32, string]:
    let parsed = try parse(input)
    return Ok(parsed + 1)

fn main() -> None:
    # `match` consumes the `Result` produced by `try expr`.
    let r: Result[int32, string] = compute('42')
    match r:
        Ok(v) => print('ok {v}')
        Err(e) => print('err {e}')
