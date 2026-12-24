enum E:
    Bad { reason: string }
    Worse

fn f(n: int32) -> Result[int32, E]:
    if n > 2:
        return Err(E.Worse)
    return Err(E.Bad { reason: `x{n}` })

fn each(n: int32) -> Result[None, E]:
    try:
        print(try f(n))
    catch Bad { reason }:
        print(reason)
    catch Worse:
        print('worse')
    return Ok(None)

fn some(n: int32) -> Result[None, E]:
    try:
        print(try f(n))
    catch Bad { reason }:
        print(reason)
    return Ok(None)

fn rest(n: int32) -> Result[None, E]:
    try:
        print(try f(n))
    catch E.Bad:
        print('bad')
    catch _:
        print('the rest')
    return Ok(None)

fn whole(n: int32) -> Result[None, E]:
    try:
        print(try f(n))
    catch error:
        print(error)
    return Ok(None)

fn main() -> None:
    for run in [each, some, rest, whole]:
        print(run(1))
        print(run(3))
