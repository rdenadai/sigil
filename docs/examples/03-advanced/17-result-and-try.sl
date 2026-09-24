# Result and try

# `Result` carries either a success value or an error value.

# `try expr` propagates the failure of a `Result`-returning call.
fn parse(value: string) -> Result[int32, string]:
    if value == 'bad':
        return Err('bad')
    return Ok(42)

# `try expr` short-circuits on `Err` and unwraps `Ok`.
fn compute(input: string) -> Result[int32, string]:
    let parsed: int32 = try parse(input)
    return Ok(parsed + 1)

fn recover(input: string) -> Result[int32, string]:
    try:
        let parsed: int32 = try parse(input)
        return Ok(parsed)
    catch Err(error):
        return Ok(0)
    finally:
        print('finished')

fn main() -> None:
    # Both success and error propagation are executable.
    let success: Result[int32, string] = compute('42')
    let failure: Result[int32, string] = compute('bad')
    print(success == Ok(43))
    print(failure == Err('bad'))
    let recovered: Result[int32, string] = recover('bad')
    match recovered:
        Ok(value) => print(value == 0)
        Err(error) => print(error)
        _ => print('unknown')
