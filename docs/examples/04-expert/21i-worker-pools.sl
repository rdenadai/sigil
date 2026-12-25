# A pool: some workers that share one queue of jobs. Each job goes to the first worker that is free.
import std.chrono.time as time
import std.concurrent.worker as worker
from std.concurrent.worker import Receiver, Sender, WorkerError

# The job brings the channel for its answer.
record Job:
    number: int64
    answer: Sender[Result[int64, WorkerError]]

record TooLarge:
    message: string

fn digit_sum_of_square(number: int64, limit: int64) -> Result[int64, Error]:
    assert(number >= 0)
    if number > limit:
        return Err(TooLarge { message: `{number} is more than {limit}` })
    let rest = number * number
    let sum: int64 = 0
    loop rest > 0:
        sum += rest % 10
        rest := rest // 10
    return Ok(sum)

# An `Error` stays in its worker. `sendable` gives one with the same message that can cross.
async fn work(jobs: Receiver[Job], limit: int64 = 1000) -> Result[None, Error]:
    loop:
        let job = try await worker.recv(jobs)
        if job is Job:
            try await worker.send(job.answer, worker.sendable(digit_sum_of_square(job.number, limit)))
        else:
            return Ok(None)

# A wrong job ends its worker, and a new one takes its place.
async fn keep(jobs: Receiver[Job]) -> Result[None, WorkerError]:
    loop:
        let failed = match await worker.join(try worker.spawn(work, jobs, limit=500)):
            Ok(_) => false
            Err(_) => true
        if not failed:
            return Ok(None)
        print('a new worker starts')

# Only the Tasks and workers of the pool keep the `Receiver`.
async fn start_pool(size: int32) -> Result[Sender[Job], WorkerError]:
    let (jobs, inbox) = try worker.channel[Job](16)
    for _ in 0..size:
        let _ = spawn(keep(inbox))
    return Ok(jobs)

async fn main() -> Result[None, Error]:
    let jobs = try await start_pool(3)
    let (answer, answers) = try worker.channel[Result[int64, WorkerError]](16)
    for number in 0..100:
        let _ = spawn(worker.send(jobs, Job { number: number, answer: answer }))

    # The answers come in the order in which the workers finish.
    let total: int64 = 0
    for _ in 0..100:
        total += try (try await worker.recv(answers)) ?? Ok(0)
    print(total)

    # A job can fail in the ordinary way, and its worker goes on.
    try await worker.send(jobs, Job { number: 501, answer: answer })
    print(try await worker.recv(answers))

    # Nobody answers a job that failed, so the wait has a limit.
    try await worker.send(jobs, Job { number: -1, answer: answer })
    match await time.timeout(worker.recv(answers), time.milliseconds(200)):
        Ok(_) => print('answered')
        Err(error) => print(error.message)
    try await worker.send(jobs, Job { number: 12, answer: answer })
    print(try await worker.recv(answers))

    # Every worker ends when the queue is closed and empty.
    worker.close(jobs)
    return Ok(None)
