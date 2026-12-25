# Hash, text and workers look only at the variants of the type argument. For docs/examples/03-advanced/15h-gadts.sl.

import std.concurrent.worker as worker

enum Expr[T]:
    Num { value: int64 } -> Expr[int64]
    Names { names: list[string] } -> Expr[list[string]]
    Wait { of: worker.Worker[int64] } -> Expr[bool]
    Two { one: Expr[T], two: Expr[T] }

fn work(e: Expr[int64]) -> Expr[int64]:
    return Expr.Two { one: e, two: e }

async fn run() -> Result[None, worker.WorkerError]:
    let one = try worker.spawn(work, Expr.Num { value: 4 })
    print(try await worker.join(one))
    return Ok(None)

async fn main() -> None:
    let four: Expr[int64] = Expr.Num { value: 4 }
    let seen: set[Expr[int64]] = {four, Expr.Num { value: 4 }, Expr.Two { one: four, two: four }}
    print(len(seen))
    let names: map[Expr[int64], string] = {four: 'four'}
    print(names.get(Expr.Num { value: 4 }, 'x'))
    print(hash(four) == hash(Expr[int64].Num { value: 4 }))
    print(await run())
