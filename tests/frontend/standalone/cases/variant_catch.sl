enum Failure[T]:
    Missing { name: string } -> Failure[int32]
    Other { cause: T }

fn original(missing: bool) -> Result[int32, Failure[int32]]:
    if missing:
        return Err(Failure.Missing { name: 'one' })
    return Err(Failure.Other { cause: 42 })

fn recover(missing: bool) -> Result[int32, Failure[int32]]:
    try:
        return Ok(try original(missing))
    catch Missing { name }:
        print(name)
        return Ok(1)
    finally:
        print('cleanup')

fn main() -> None:
    print(recover(true))
    print(recover(false))
