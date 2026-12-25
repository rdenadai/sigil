---
sep: 069
status: accepted
proposed: 2026-12-25
approved: 2026-12-25
implemented:
superseded-by:
---

# Stopping a Service

> **Status:** accepted. Answers #504. Uses nothing of a web framework, and one can use it.

## Motivation

`systemd`, Docker, and Ctrl+C ask a program to stop with a signal. Today it ends at once, in the
middle of whatever it was doing: requests are cut, and `finally` blocks do not run. A service has
to stop taking work, finish what it has, and end within a time that somebody chose.

## Proposal

Two functions in `std.process`:

```sigil
import std.net as net
import std.process as process
import std.time as time

async fn main() -> Result[None, Error]:
    let server = try await net.listen('0.0.0.0', 8080)
    let _ = spawn(serve(server))

    await process.wait_for_stop()                # SIGTERM or Ctrl+C
    net.stop(server)                             # no new clients
    process.finish_within(time.seconds(30))      # the present ones have 30 seconds
    return Ok(None)
```

| Function | Meaning |
|---|---|
| `await wait_for_stop()` | an `int32`: waits until somebody asks the program to stop, and gives `SIGTERM` or `SIGINT` |
| `finish_within(limit: Duration)` | from now on, the program has this long to end |

### `wait_for_stop`

- It is a wait like the others. No code of the program runs inside a signal handler, so there is
  nothing that this code may not do.
- From the first call on, `SIGTERM` and `SIGINT` no longer end the program by themselves. A
  program that never calls it ends at once, as today.
- A second signal ends the program at once, with the status that the signal gives. So Ctrl+C twice
  always works.
- Several Tasks can wait, and a call after the signal returns at once.
- It works in every worker, and one signal wakes them all. Each worker then stops its own
  listener, with no channel between them.
- A child process has the usual handling of the signals again.

### `finish_within`

- `async main` already waits for the Tasks that it spawned ([SEP-023](023-async-await.md)) and for
  its workers ([SEP-045](045-workers-and-isolates.md)), without a limit. This sets one.
- At the limit, the Tasks and the workers that are left are cancelled, and their `finally` blocks
  run. The program prints how many there were, and ends with status 1.
- One more second later the process ends, whatever still runs. A worker that computes without an
  `await` cannot hold it.
- When everything ends earlier, the program ends earlier, with the status of `main`.
- In a worker, it holds for the Tasks of that worker. A second call can only make the time
  shorter.

## Rules

- Linux only, like the servers. Elsewhere the call is a compile error.
- A program that is a C library ([SEP-038](038-ffi.md)) cannot call them: the signals belong to
  the program that uses it.

## Implementation notes

- `uv_signal_t`, one for each event loop, started by the first call.
- Tests with real child processes: one and two signals, before and after the call, with clients in
  the middle of an answer, a `finally` that awaits, workers that listen with `shared=true`, a
  worker that never awaits, and the status in each case. ASan and TSan where they work.

## Alternatives considered

- **`on_signal(number, callback)`**, for any signal. A callback runs in the middle of other code,
  and each program would write the same loop. `SIGHUP` and others can come when someone needs
  them.
- **`server.shutdown(limit)`**. It knows only the clients of one listener, and a service has other
  work as well.
- **Doing it all without a call**, for each program that has a server. A signal that suddenly
  takes 30 seconds is a surprise.

## Decisions

| Question | Decision |
|---|---|
| The status when the limit was reached: 1, or 0? | 1: work was lost, and a supervisor should see it |
| Two functions, or one `wait_for_stop(finish_within=...)`? | two: between them the program stops its listeners |

## Not included

- Other signals, and a new version that takes over the listener of the old one. With
  `shared=true`, start the new one first.
- A page that says whether the service is ready. That belongs to a framework.

## See also

- [SEP-044: Child Processes and Shared Memory](044-process.md)
- [SEP-064: TCP Servers](064-tcp-servers.md)
