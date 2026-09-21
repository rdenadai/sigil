# Result and try

# `Result` carries either a success value or an error value.

# `try expr` propagates the failure of a `Result`-returning call.
fn parse(value: string) -> Result[int32, string]:
    return Ok(0)

# `try expr` short-circuits on `Err` and unwraps `Ok`.
fn compute(input: string) -> Result[int32, string]:
    let parsed: int32 = try parse(input)
    return Ok(parsed + 1)

fn main() -> None:
    # Result construction and try propagation are executable.
    let result: Result[int32, string] = compute('42')
