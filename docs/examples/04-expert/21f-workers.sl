# Workers use several processors: each one runs a function in its own thread.
# Values go to a worker and back as copies, so two workers never change the
# same object. A channel carries values while the workers run.
import std.system.shared as shared
import std.concurrent.worker as worker
from std.system.shared import SharedBuffer
from std.concurrent.worker import Receiver, Sender, Worker, WorkerError

record Found:
    low: int32
    high: int32
    primes: list[int32]

record NoNumbers:
    message: string

fn is_prime(number: int32) -> bool:
    if number < 2:
        return false
    let divisor = 2
    loop divisor * divisor <= number:
        if number % divisor == 0:
            return false
        divisor += 1
    return true

fn find_primes(low: int32, high: int32) -> Found:
    let primes: list[int32] = []
    for number in low..high:
        if is_prime(number):
            primes.append(number)
    return Found { low: low, high: high, primes: primes }

# One worker for each part, with the arguments of its function. `join` waits for the end of a worker and gives its result.
async fn count_primes() -> Result[None, WorkerError]:
    let started: list[Worker[Found]] = []
    for part in 0..4:
        started.append(try worker.spawn(find_primes, part * 1000, high=(part + 1) * 1000))
    for one in started:
        let found = try await worker.join(one)
        print(`{len(found.primes)} primes from {found.low} to {found.high - 1}`)
    return Ok(None)

# An async entry can wait. A full channel makes the sender wait for the receiver.
async fn read_lines(out: Sender[string]) -> Result[None, WorkerError]:
    for line in ['red', 'green', 'blue']:
        try await worker.send(out, line)
    worker.close(out)
    return Ok(None)

async fn receive_lines() -> Result[None, WorkerError]:
    let (out, lines) = try worker.channel[string](1)
    let _ = try worker.spawn(read_lines, out)
    loop:
        let line = try await worker.recv(lines)
        if line is None:
            break
        print(line)
    return Ok(None)

# A shared buffer is the only memory that two workers see.
fn add(total: SharedBuffer) -> None:
    for _ in 0..1000:
        shared.atomic_add_i64(total, 0, 1)

async fn add_together(total: SharedBuffer) -> Result[None, WorkerError]:
    let started: list[Worker[None]] = []
    for _ in 0..3:
        started.append(try worker.spawn(add, total))
    for one in started:
        try await worker.join(one)
    print(`together: {shared.atomic_load_i64(total, 0)}`)
    return Ok(None)

# A mistake ends only its worker. The program sees it as an error.
fn third(numbers: list[int32]) -> int32:
    return numbers.get(2)

# An ordinary failure is an error of the same `join`. Only its message crosses.
fn largest(numbers: list[int32]) -> Result[int32, Error]:
    if len(numbers) == 0:
        return Err(NoNumbers { message: 'no numbers' })
    let found = numbers.get(0)
    for number in numbers:
        found := max(found, number)
    return Ok(found)

fn show(result: Result[int32, WorkerError]) -> None:
    match result:
        Ok(number) => print(number)
        Err(error) => print(`{error.reason}: {error.message}`)

async fn see_failures() -> Result[None, WorkerError]:
    show(await worker.join(try worker.spawn(third, [1, 2])))
    show(await worker.join(try worker.spawn(largest, [4, 9, 2])))
    show(await worker.join(try worker.spawn(largest, [])))
    return Ok(None)

async fn main() -> Result[None, WorkerError]:
    try await count_primes()
    try await receive_lines()
    match shared.allocate(8):
        Ok(total) => try await add_together(total)
        Err(error) => print(error.message)
    return await see_failures()
