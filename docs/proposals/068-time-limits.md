---
sep: 068
status: accepted
proposed: 2026-12-25
approved: 2026-12-25
implemented:
superseded-by:
---

# Time Limits for Tasks

> **Status:** accepted. Answers #506. Needed by a web server (#207).

## Motivation

A client that connects and then says nothing holds its connection for ever. Every server on the
open network needs a limit, and `std.net` has none ([SEP-064](064-tcp-servers.md)).

A program cannot write one. It can `cancel` the work from another Task after a sleep, but who
awaits a cancelled Task is cancelled too ([SEP-023](023-async-await.md)), so nobody gets an
answer.

## Proposal

One function in `std.time`:

```sigil
import std.time as time

async fn main() -> None:
    match await time.timeout(report(), time.seconds(5)):
        Ok(text) => print(text)
        Err(error) => print(error.message)     # no result after 5s
```

```text
async fn timeout[T](work: Task[T], limit: Duration) -> Result[T, TimeoutError]

export record TimeoutError:
    message: string
```

- `Ok(value)` when the work ends in time. A result that is there when the limit is reached counts.
- At the limit the work is cancelled, as with `cancel`: it stops at its `await`, and its `finally`
  blocks run. `timeout` returns after them. The caller is not cancelled.
- When the caller is cancelled, the work is cancelled too.
- Work that computes without an `await` cannot be stopped, and holds the thread. `timeout` returns
  when it lets go. Such work belongs in a worker.
- If something else cancels the work, the caller is cancelled as well, as with `await`.
- With a limit of zero or less, only work that has already ended gives `Ok`.
- There is no `reason`: only one thing can go wrong
  ([SEP-061](061-errors-of-the-standard-library.md)).

### Work that can fail

Most work of a server gives a `Result` itself. The two stay apart, one inside the other, so
nothing is lost:

```sigil
async fn answer(client: TcpStream) -> Result[None, Error]:
    let read = try await time.timeout(net.read(client, 1024), time.seconds(10))   # TimeoutError
    let data = try read                                                           # NetError
    ...
```

### Several steps with one limit

Give `timeout` the Task of an `async fn` that does all of them. A limit for a whole connection is
`time.timeout(answer(client), time.minutes(1))` in the function that accepts.

## Implementation notes

- A native like `sleep`, with the timer and the Task in one waiter, because Sigil code cannot
  catch a cancelled Task.
- Tests: ends before, at, and after the limit; `finally` that awaits; both cancelled at once;
  nested limits, where the shorter one wins; a `read`, an `accept`, a `recv`, a child process, and
  a file as the work, each under ASan; 10,000 timers.

## Alternatives considered

- **A `timeout` parameter for each function** of `std.net`, `std.process`, and others. The same
  thing many times, and never for the functions of a program.
- **`None` at the limit**, an `Option[T]`. Shorter, but a `recv` that gives `None` already has a
  meaning, and `try` could not pass it on.
- **One flat `Result[T, Error]`** for work that can fail. The program could no longer ask for the
  `reason` of a `NetError`.
- **A block**, `with timeout(...)`. New syntax for what a function does.

## Decisions

| Question | Decision |
|---|---|
| Work that can fail: one `Result` inside the other, or one flat `Result[T, Error]`? | inside: the type of each error stays |

## Not included

- Limits for code that is not async.
- Repeating a call that failed.

## See also

- [SEP-023: Async and Await](023-async-await.md)
- [SEP-060: Time and Random Numbers](060-time-and-random.md)
