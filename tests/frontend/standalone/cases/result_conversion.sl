record Failure:
    message: string

fn original(ok: bool) -> Result[string, Failure]:
    if ok:
        return Ok('native result')
    return Err(Failure { message: 'native error' })

fn converted(ok: bool) -> Result[string, Error]:
    return original(ok)

fn show(value: Result[string, Error]) -> None:
    match value:
        Ok(text) => print(text)
        Err(problem) => print(problem.message)

fn main() -> None:
    show(converted(true))
    show(converted(false))
