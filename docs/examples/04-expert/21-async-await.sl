# Async, await, cold Tasks, and a cooperative single-threaded I/O executor.
# Parses and type-checks once std.io exists (SEP-040); not runnable yet.
from std.io import sleep, IoError

async fn fetch_user(id: int32) -> Result[string, IoError]:
    try await sleep(10)
    return Ok(`user-{id}`)

async fn main() -> Result[None, IoError]:
    # Calling an async function creates a cold Task. spawn queues both Tasks
    # before either is awaited; the timer waits overlap rather than block.
    let first: Task[Result[string, IoError]] = spawn(fetch_user(1))
    let second: Task[Result[string, IoError]] = spawn(fetch_user(2))
    print(try await first)
    print(try await second)
    return Ok(None)
