# Async, await, cold Tasks, and a cooperative single-threaded I/O executor.
# The two timer waits overlap on the event loop (SEP-023, SEP-040).
import std.chrono.time as time

async fn fetch_user(id: int32) -> string:
    await time.sleep(time.milliseconds(10))
    return `user-{id}`

async fn main() -> None:
    # Calling an async function creates a cold Task. spawn queues both Tasks
    # before either is awaited; the timer waits overlap rather than block.
    let first: Task[string] = spawn(fetch_user(1))
    let second: Task[string] = spawn(fetch_user(2))
    print(await first)
    print(await second)
