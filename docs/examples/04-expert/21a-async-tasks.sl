# Async functions, cold Tasks, spawn, await, and cancel, without I/O.
# sigilc --check accepts it; code generation lands with the executor (SEP-023, SEP-040).

async fn square(value: int32) -> int32:
    return value * value

fn later(value: int32) -> Task[int32]:
    # A plain function may return a cold Task; square does not run yet.
    return square(value)

async fn main() -> None:
    # spawn starts both Tasks before either is awaited.
    let first: Task[int32] = spawn(square(3))
    let second = spawn(later(4))
    print((await first) + (await second))

    # A cold Task that is never awaited or spawned never runs.
    let unused = square(5)
    cancel(unused)
    let _ = square(6)

    print(await square(7))
