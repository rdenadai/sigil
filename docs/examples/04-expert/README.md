# Expert examples

Effects, concurrency, pipelines, C interfaces and proofs.
The [language guide](../../lang/04-expert/README.md) explains each feature.

Run one from the repository root:

```sh
sigil run docs/examples/04-expert/20-effects.sl
```

## Effects

Effects and handlers.

| Program | Feature | Status |
|---|---|---|
| [`20-effects.sl`](20-effects.sl) | Effects and handlers | passing |
| [`20b-effects-result-catch.sl`](20b-effects-result-catch.sl) | Effects and Result recovery | passing |
| [`20c-effect-input.sl`](20c-effect-input.sl) | Answer an input request with a synchronous effect handler | passing |
| [`20d-effect-clauses.sl`](20d-effect-clauses.sl) | Loops, `try/catch` and forwarding in a handler clause, and a local function that waits | passing |
| [`20e-effect-values.sl`](20e-effect-values.sl) | The receiver of a call that waits for an argument, and values that convert in a function with effects | passing |
| [`20f-effect-places.sl`](20f-effect-places.sl) | `perform` in a junction, a guard, a template, and the expression of a `handle` | passing |

## Async and concurrency

Tasks, child processes, shared memory, workers and time limits.

| Program | Feature | Status |
|---|---|---|
| [`21-async-await.sl`](21-async-await.sl) | Cold Tasks, async main, spawn, and await over `std.files.io` timers | passing |
| [`21a-async-tasks.sl`](21a-async-tasks.sl) | Async functions, cold Tasks, spawn, await, and cancel without I/O | passing |
| [`21c-async-files.sl`](21c-async-files.sl) | `io.read_text`, `io.write_bytes`, and the others in async code | passing |
| [`21d-child-processes.sl`](21d-child-processes.sl) | `std.system.process`: run a program, talk to a child through pipes, and stop it with a signal | passing |
| [`21e-shared-memory.sl`](21e-shared-memory.sl) | `std.system.shared`: two child processes read one buffer and add to one total | passing |
| [`21f-workers.sl`](21f-workers.sl) | `std.concurrent.worker`: threads that compute in parallel, a channel, shared memory, and a worker that fails | passing |
| [`21h-time-limits.sl`](21h-time-limits.sl) | `time.timeout`: a client that says nothing, and one limit for several steps | passing |
| [`21i-worker-pools.sl`](21i-worker-pools.sl) | `std.concurrent.worker`: workers that share one queue of jobs, and a new worker for one that failed | passing |
| [`21j-stopping-a-service.sl`](21j-stopping-a-service.sl) | `std.system.process`: a server that answers its clients before it stops, and a limit for the rest | passing |
| [`21n-task-groups.sl`](21n-task-groups.sl) | `tasks.group`: a page whose Tasks end with it, after a result, an error, and a time limit | passing |
| [`21q-async-injection.sl`](21q-async-injection.sl) | `@inject` in asynchronous code: releases also after a cancel | Sigil compiler only |

## Network and services

TCP, TLS, HTTP, async SQLite and a complete web service.

| Program | Feature | Status |
|---|---|---|
| [`21g-tcp-server.sl`](21g-tcp-server.sl) | `std.network.net`: a server and its clients in one program, one Task for each client | passing |
| [`21m-http.sl`](21m-http.sl) | `std.network.http`: a server and its client in one program, JSON, a body in pieces, and a handler that is called without a network | passing |
| [`21k-async-sqlite.sl`](21k-async-sqlite.sl) | `sqlite.connect`: the calls of `std.data.sqlite` with `await`, and a query that is cancelled | passing |
| [`21l-tls.sl`](21l-tls.sl) | `std.network.net` with TLS: a certificate for one day, a server and a client, and two checks that fail | passing |
| [`21o-http-async-adapter.sl`](21o-http-async-adapter.sl) | An async HTTP adapter with routing, repeated values, JSON and request errors | passing |
| [`21p-http-sync-adapter.sl`](21p-http-sync-adapter.sl) | The same adapter using the synchronous HTTP interface | passing |
| [`34-web-service/main.sl`](34-web-service/main.sl) | A web service in four files: settings with a secret, a router with methods as handlers, JSON, a form, an upload, cookies, a file and a stream, SQLite, a password and a session, a log, time limits, and workers that share a port | passing |

## Generators and pipelines

Generators, iterators and lazy pipelines.

| Program | Feature | Status |
|---|---|---|
| [`21b-generators.sl`](21b-generators.sl) | Generators with `yield` and `yield from`, early release, and pipelines | passing |
| [`26-iterators.sl`](26-iterators.sl) | List and range iterators | passing |
| [`27-lazy-pipeline.sl`](27-lazy-pipeline.sl) | Observe when a lazy pipeline runs and where `take` stops it | passing |
| [`27b-pipeline-stages.sl`](27b-pipeline-stages.sl) | `transform`, `filter`, `skip`, `take`, `to_list`, `reduce`, `each`, and `next` | passing |

## C interface

Calls to C, callbacks and C structs.

| Program | Feature | Status |
|---|---|---|
| [`28-c-ffi.sl`](28-c-ffi.sl) | Call libc functions, name them with `as`, and export a Sigil function to C | passing |
| [`28b-c-callbacks.sl`](28b-c-callbacks.sl) | Pass Sigil functions to `qsort` as C callbacks | passing |
| [`28c-c-structs.sl`](28c-c-structs.sl) | `@repr(C)` structs, read and written through pointers in `unsafe:` | passing |

## Correctness

Pure functions, contracts, refinements, `--verify`, `comptime` and linear types.

| Program | Feature | Status |
|---|---|---|
| [`23-linear-types.sl`](23-linear-types.sl) | `linear`, `affine`, and `@finishes`: a transaction and a file that must end correctly | passing |
| [`29-pure-functions.sl`](29-pure-functions.sl) | `pure fn`, read-only parameters, `& {}` on a callable type, and a pure protocol method | passing |
| [`30-contracts.sl`](30-contracts.sl) | `requires`, `ensures`, and `invariant`, a contract that an override keeps, and `ensures` on a `Result` | passing |
| [`30b-loop-contracts.sl`](30b-loop-contracts.sl) | `invariant` and `decreases` of `loop` and `for` | passing |
| [`30c-recursion-contracts.sl`](30c-recursion-contracts.sl) | `decreases` of functions that call themselves or each other | passing |
| [`30d-tail-recursion.sl`](30d-tail-recursion.sl) | Consecutive tail calls reuse the frame, including entry checks | passing |
| [`31-refinement-types.sl`](31-refinement-types.sl) | Types with a condition over a number, a string, a record, and another such type; `Name.from` with `try`; a property test with valid values | passing |
| [`32-static-verification.sl`](32-static-verification.sl) | Contracts and a refinement that `--verify` proves with z3 | passing |
| [`32a-verified-lists.sl`](32a-verified-lists.sl) | Records, lists and arrays that `--verify` proves with z3 | passing |
| [`32b-verified-strings.sl`](32b-verified-strings.sl) | Strings that `--verify` proves with z3 | passing |
| [`32c-lemmas.sl`](32c-lemmas.sl) | `lemma fn`: proofs by induction that the solver cannot find alone | passing |
| [`33-comptime.sl`](33-comptime.sl) | `comptime`: values, tables and records that the compiler computes, an array length from a function, and a fact that the build proves | passing |

## Reserved syntax

Planned features that the compiler still refuses.

| Program | Feature | Status |
|---|---|---|
| [`22-regions-and-defer.sl`](22-regions-and-defer.sl) | `region`, `defer`, `errdefer` | xfail reserved |
| [`24-hot-reload.sl`](24-hot-reload.sl) | `live`, `reloadable` | xfail reserved |
| [`25-macros.sl`](25-macros.sl) | Hygienic macros | xfail reserved |
