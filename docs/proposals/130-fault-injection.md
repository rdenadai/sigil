---
sep: 130
status: proposed
proposed: 2027-01-02
approved:
implemented:
superseded-by:
categories: [testing, filesystem, concurrency]
depends-on: [061, 123]
related: [056, 060, 068, 122]
---

# Deterministic Simulation and Fault Injection

> **Status:** proposed. Design only.

## Motivation

A save operation can succeed in development and lose the old document
when the disk fills. A retry test should not wait a real minute. Give
each test its own services, scripted failures and a reproducible event
history using ordinary parameters and the providers of SEP-123.

## Proposed interfaces

Propose `std.testing.sim`. Each `World()` owns a new empty filesystem,
a clock starting at zero and an empty event log. No global overrides.

- `World.files: MemoryFS` and `World.clock: VirtualClock` are stable handles
  for that world. `MemoryFS` and `DiskFS` satisfy an exported `TextStore`
  protocol with `read_text(path: string) -> Result[string, IoError] & {Blocking}`
  and `write_text(path: string, text: string, atomic: bool = false) -> Result[None, IoError] & {Blocking}`.
  `DiskFS()` forwards to `std.files.fs`. Only an explicit disk adapter uses
  host paths. Use the existing `IoReason` and `IoError` from `std.files.io`.
- `MemoryFS.fail_next(op: Operation, reason: IoReason) -> None` queues
  a one-shot failure before the next matching `Read`, `Write` or `Replace`.
  `Replace` is the commit point of an atomic write. Rules are FIFO per
  operation. `pending() -> int64` counts unconsumed rules.
- `VirtualClock.now_ms() -> int64` reads monotonic milliseconds.
  `advance(ms: int64) -> Result[None, ClockError]` rejects `Negative` and
  `Overflow` without changing time. `sleep(ms: int64)` is an async method
  returning `Result[None, ClockError]`. Register at first poll. Zero is
  ready immediately. Release ties in registration order.
- `World.events() -> list[Event]` returns a detached snapshot. Each event
  has `index: int64` starting at zero, `time_ms: int64`, `op: Operation`,
  `path: string` and `failure: Option[IoReason]`. Record filesystem events
  only. `World.reset() -> None` restores initial state between trials.

- `World.cut(index: int64, after: bool = false) -> None` arms a one-shot
  power cut at the zero-based log index of a Write or Replace. From that
  boundary on, the memory filesystem is dead: every operation returns
  `Err(IoError)` with `IoReason.Closed`, changes no committed bytes and logs
  no event, including those of `finally` blocks. Nothing is unwound.
  `World.run(work: Callable[None], recover: Callable[None]) -> bool` runs
  `work`, drops staged data, revives the filesystem and runs `recover`.
  Return true only if recovery ran after the requested cut. Invalid, missed
  and nonmutating targets return false and do not run `recover`. Disarm on
  exit. Never catch assertions or program traps.
- The cut covers the memory filesystem only. `work` and `recover` are
  synchronous, and `TextStore` covers the blocking calls of `std.files.fs`,
  not the asynchronous ones of `std.files.io`. `work` must handle `Err`
  after the cut: a failed `!` or `assert` still ends the test.

These are ordinary stateful operations. No purity claim or grammar change.

### Cooperative schedules

- `sigil test PATH --schedules N` runs each selected async test under
  up to N distinct schedules (1 to 100000). Plain tests run once.
  `--seed` fixes tie ordering, default 0 in this mode. A trial starts
  from fresh providers, clock, scheduler and task IDs.
- `sigil test PATH --schedule TOKEN` replays one failure, selecting the
  test identified by the trace. Mutually exclusive with schedule search,
  filters, seed and property replay. Refuse generated trials, real I/O,
  workers, FFI and untracked timers in either mode. Disable result reuse.
- `async fn checkpoint() -> None` in `std.concurrent.checkpoint` marks a
  point where a schedule may switch tasks. Outside a scheduled trial it does
  nothing, so production code may call it and links no simulator.

## Complete examples

Proposed test with the same provider signature used by production.

```sigil
import std.testing.sim as sim
from std.files.io import IoError, IoReason

fn disk() -> sim.TextStore:
    return sim.DiskFS()

@inject(store=disk)
fn save(text: string, store: sim.TextStore) -> Result[None, IoError]:
    return store.write_text('/note', text, atomic=true)

test 'failed replacement preserves old content':
    let world = sim.World()
    let files = world.files
    let first = save('first', store=files)
    assert first == Ok(None)
    files.fail_next(sim.Operation.Replace, IoReason.NoSpace)
    let failure = match save('second', store=files):
        Err(error) => error.reason == IoReason.NoSpace
        Ok(_) => false
    assert failure
    assert files.read_text('/note') == Ok('first')
    assert files.pending() == 0
```

The explicit argument suppresses the disk provider. The five events are
write, replace, write, failed replace and read. Without `atomic=true` the
replacement rule stays pending and this test must fail.

### Lost update

Proposed second test for a separate file `counter_test.sl`.

```sigil
from std.concurrent.checkpoint import checkpoint

class Counter:
    pub value: int32 = 0

async fn increment(counter: Counter) -> None:
    let old = counter.value
    await checkpoint()
    counter.value := old + 1

test 'both increments count':
    let counter = Counter()
    let left = spawn(increment(counter))
    let right = spawn(increment(counter))
    await left
    await right
    assert counter.value == 2
```

Run `sigil test counter_test.sl --schedules 100`. A schedule where both
reads precede either write ends at 1. Expect a failed assertion and a
replay token. Moving the read after the checkpoint removes this race.

## Semantics

Assign IDs by spawn order. At dispatch, suspension, wakeup, cancellation
or checkpoint, choose a runnable task at random from the seed. Each trial
derives its own seed, so a bounded budget varies early decisions as well as
late ones. Advance virtual time to the earliest
registered deadline only if no task can run. Pending tasks with no
runnable task or wake source constitute a deadlock. Report blocked task
IDs and last await sites. Retain the ordinary wall timeout for busy loops.

Stop on the first failure, drain child tasks and run cleanup. A bounded
pass reports schedules sampled, never a proof. Record test identity,
source and toolchain digest, ordered ready sets, selected IDs and timer
events in a versioned local trace. The token identifies this trace.
Reject missing or divergent traces at the first mismatched step with
exit 2 and `schedule replay diverged`. Never silently start a new search.


Require absolute slash paths in memory. Reject empty segments, dot
segments, NUL and trailing slash with `InvalidArgument` before consuming
a rule. The namespace is a flat map of full paths. Absence gives `NotFound`.
An ordinary successful write replaces the whole string. An atomic write
stages privately, then commits in a separate step. Failed staging does
not attempt replacement. Failed replacement discards the staged value.

For a cut sweep, run setup in a fresh world and record the successful
operation history. For each mutation index repeat setup, cut immediately
before or after that mutation and run the recovery check against committed
bytes. Compare event prefixes and flag divergence.
This is a documented harness recipe over the simulator. A cut after a
successful replacement leaves the new bytes. No host durability claim.

Share a world only within one cooperative executor. Each step completes
before another runs. Cancellation deregisters sleepers. Reset cancels
pending waits before clearing events and time. Do not reuse a world across
generated cases, shrink attempts or jobs. Drop it after teardown.

## Error handling

Report scripted I/O failures at the operation via `Err(IoError)`. Preserve
the reason, with a message such as `simulated Replace failed at /note`.
No fallback to disk. An unconsumed rule is observable through `pending`.
On a failed assertion the runner may attach operation indices and reasons
but must omit payloads. Invalid adapter signatures fail ordinary protocol
checking at the provider or argument.

## Implementation notes

Implement the map, scripts, handles and log in Sigil. Reuse task wakeups
and a test-only ready queue in the runtime
for virtual sleepers without changing production time. Ship the real
adapter in a neutral module with a testing re-export so production does
not link simulator storage. Specifically expose `TextStore` and `DiskFS`
from `std.files.store`. No new native library.

## Performance and memory

Expected map work is O(path bytes + payload bytes) per write. Retain
O(live data + logged paths + rules) bytes. Use O(log n) per timer for n
sleepers. For N schedules of D decisions record O(N*D) decisions in the
worst case, bounding individual traces at 100000 decisions and reporting
incomplete runs as failures on overflow. Under `tests/benchmarks/simulation/` compare 10k writes and
timer releases with a plain map and sorted deadlines. Require zero host
file operations from the memory adapter and no wall waits for simulated
time. Report median, p95, RSS and retained bytes over 20 normal and
optimized runs with OS, CPU, LLVM and compiler versions. Targets only.

## Alternatives considered

Process-wide hooks affect unrelated tests. Temporary directories exercise
real platform semantics but cannot reliably trigger a particular failure.
Keep both real adapter contract tests and deterministic simulation.

## Decisions

- A cut leaves the disk dead while the program keeps running.
- Production code may call `checkpoint`, which does nothing outside a scheduled trial.

## Decisions for review

No open question. Approval of the proposal is the remaining decision.

## Validation

Run the shared read/write contract on memory and a disposable directory.
Cover missing files, Unicode, invalid paths, multiple rules, partial
setup, reset with sleepers, tied deadlines, overflow, cancellation and
parallel isolated jobs. Replay the lost update, a lock cycle, cancellation
during cleanup and a stale token. Compare all schedules of two short
tasks against a hand-enumerated set. Check every cut of a two-write update and compare
to an independent committed-state oracle on each native target.

## Not included

No transparent syscall interception, OS crash emulator, real disk power
loss guarantees, packet simulator or arbitrary thread scheduling.

## Delivery and references

Deliver file adapters and scripted operations first, then clocks, recovery
examples and the cooperative scheduler. The SEP stays `partial` until all of
them are delivered. See [providers](123-dependency-injection-and-managed-resources.md) and
[typed errors](061-errors-of-the-standard-library.md).

## Revision history

### Update — 2027-01-02

Review before approval. `World.cut` is now a dead memory filesystem, which a library can implement, instead of an interruption that needed a runtime mechanism. Stated its limits. `checkpoint` moved to `std.concurrent.checkpoint` so that production code links no simulator. Schedule search is seeded random instead of depth first. Fixed the lost update example, which assigned a field with `=`. Kept the design references on Sigil specifications. Compatibility: none, the proposal is not implemented.

Recorded the answers of the review under Decisions. The status stays proposed.
