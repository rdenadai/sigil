---
sep: 069
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [concurrency, system]
depends-on: [040]
related: [044, 064, 093]
---

# Stopping a Service

> **Status:** implemented. Answers #504. Uses nothing of a web framework, and one can use it.

**Guide:** [Child Processes](../lang/04-expert/10-processes.md#stop-a-service), [`std.system.process`](../lang/std/system/process.md#stop-this-program). **Example:** [`21j-stopping-a-service.sl`](../examples/04-expert/21j-stopping-a-service.sl).

## Motivation

`systemd`, Docker, and Ctrl+C ask a program to stop with a signal. Without this SEP it ends at once,
in the middle of whatever it was doing: requests are cut, and `finally` blocks do not run. A service has
to stop taking work, finish what it has, and end within a time that somebody chose.

## Proposal

Two functions in `std.system.process`:

```sigil
import std.network.net as net
import std.system.process as process
import std.chrono.time as time

async fn main() -> Result[None, Error]:
    let server = try await net.listen('0.0.0.0', 8080)
    let _ = spawn(serve(server))

    let _ = await process.wait_for_stop()            # SIGTERM or Ctrl+C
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
- From the first call on, before the `await`, `SIGTERM` and `SIGINT` no longer end the program by
  themselves. A program that never calls it ends at once, as before.
- A second signal ends the program at once, with the status that the signal gives. So Ctrl+C twice
  always works, also when the program computes and no event loop runs.
- A signal that the program was started to ignore stays ignored, as with `nohup`.
- Several Tasks can wait, and a call after the signal returns at once.
- It works in every worker, and one signal wakes them all. Each worker then stops its own
  listener, with no channel between them.
- A child process has the usual handling of the signals again.

### `finish_within`

- `async main` already waits for the Tasks that it spawned ([SEP-023](023-async-await.md)) and for
  its workers ([SEP-045](045-workers-and-isolates.md)), without a limit. This sets one.
- At the limit, the Tasks and the workers that are left are cancelled, and their `finally` blocks
  run. The program prints how many there were, and ends with status 1. `main` is one of the Tasks,
  and a status other than 0 that it returned stays.
- One more second later the process ends, whatever still runs. Work without an `await` cannot hold
  it, in a worker or in `main`, and neither can an output that nobody reads.
- When everything ends earlier, the program ends earlier, with the status of `main`.
- In a worker, it holds for the Tasks of that worker and for the workers that it started. When its
  function was cancelled, `join` gives `Cancelled`. The status of the program is 1 there, too: work
  was lost. Only the call in the main thread ends work without an `await`.
- A second call can only make the time shorter.
- It holds for the whole program, not for one server: what comes after a server has stopped is
  under the same limit.

## Rules

- Linux is tested, and macOS is best effort, like the rest of `std.system.process`.
- A C library ([SEP-038](038-ffi.md)) cannot call them, and the compiler says so: the signals
  belong to the program that uses it.

## Implementation notes

- One signal handler, and a pipe that each event loop watches. The handler writes one byte that
  nobody reads, so a loop that starts later wakes up as well. The handler also gives the signals
  their old meaning back, which `uv_signal_t` cannot do while the program computes.
- A timer in the event loop cancels the Tasks and the workers. A thread of its own ends the
  process one second later.
- Cancelling a worker now also stops the Tasks that its function left behind.
- Tests, in `tests/e2e/process/test_stopping.py`, with real signals: one and two, with clients in
  the middle of an answer, several workers, work that never awaits, and the status in each case.
  With ASan and TSan.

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

## Revision history

### Update — 2026-12-28

- Linked service shutdown to executor behavior, child processes, servers and task
  groups.
