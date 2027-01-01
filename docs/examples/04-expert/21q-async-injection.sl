# SEP-123: an asynchronous scope releases after the body, also when it is cancelled.
# The native compiler builds this program; the Python reference compiler does not.
from std.chrono.time import sleep, Duration

async fn pause(milliseconds: int64) -> None:
    let _ = await sleep(Duration(milliseconds * 1000000))

async fn ticket() -> Resource[int32]:
    await pause(1)
    print('take')
    yield 21
    await pause(1)
    print('give back')

@inject(ticket)
async fn twice(ticket: int32) -> int32:
    return ticket * 2

@inject(ticket)
async fn waits(ticket: int32) -> None:
    await pause(1000)
    print('never')

async fn main() -> None:
    print(await twice())
    let running = spawn(waits())
    await pause(30)
    cancel(running)
    await pause(30)
    print('done')
