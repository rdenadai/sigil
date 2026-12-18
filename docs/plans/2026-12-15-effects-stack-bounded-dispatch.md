# Stack-Bounded Effect Dispatch Plan

This plan removes the native stack limit of synchronous effect handlers
([SEP-022](../proposals/022-effects.md)). It continues the
[effects implementation plan](2026-10-08-effects-async-implementation.md),
whose frame traversal section already made clone and release iterative. Every
step below is implemented.

## Problem

A loop that performs one operation per iteration resumes its handler once per
iteration, and each resume kept a native frame until the whole computation
completed. An iterative path existed, but a syntactic whitelist selected it:
an `int32` result, a statically known function without `try` or nested
handlers, no calls except to pure functions, every operation covered, and two
clause shapes. A `print` was enough to disable it.

Measured with the default 8 MiB stack, before this plan:

| Program (N iterations) | Native, 50,000 | Native, 200,000 | ASan, 50,000 |
| --- | --- | --- | --- |
| `finally` in the computation, handled inside `route` | passes | overflows | overflows |
| The same, with a last operation for an outer multi-shot handler | passes | overflows | overflows |
| The same, with a `string` result | passes | overflows | overflows |
| `finally` in the computation, handled directly in `main` | passes | overflows | passes |
| Loop whose iterations mostly do not perform | passes | overflows | overflows |

## Recursion cycles

Names refer to functions in the generated IR.

1. **Resume.** `.sigil.effect.run.N` clones the request, calls its callback,
   and calls itself with the outcome. The clone is released and the clause
   continues only after that call returns. The `string` twin is
   `.sigil.effect.run.managed.N`.
2. **Suspended clauses.** When an operation leaves the handler while resumes
   are pending, each level wraps the outcome in a `.sigil.effect.clause.bind.N`
   frame. `bind.N.resume` calls the callback of its child, which is the next
   `bind.N.resume`, so continuing a chain of N frames nests N calls.
3. **Repeated forwarding.** `.sigil.effect.delegate.N.resume` enters the runner
   again. If that run suspends with its own pending resumes, the new chain goes
   inside the old one, so cycle 2 grows across suspensions. Each delegated
   frame also kept its predecessors alive as ancestors.
4. **Quiet body loops.** `<function>.effect.loop.N` calls itself to advance
   when an iteration completes without suspending. No handler is involved.
5. **Program recursion.** A recursive effectful function keeps one
   continuation per call. This is the program's own depth, not a dispatch
   cost, and is out of scope.

Clone and release already traverse frames through a per-operation worklist
and do not add a cycle.

## Candidate designs

### A. Reify the pending resumes and drive them from one loop

Represent a pending resume as a heap frame and keep the stack of them in a
single loop per handler. A suspension moves the stack into the suspended frame,
and resuming that frame enters the same loop with the same stack. It removes
cycles 1 to 3 together, because a suspended handler holds one list instead of N
nested closures, and the list is an ordinary clonable frame. The cost is one
allocation per resume and a change in how clause code reports a resume.

### B. Generic runtime trampoline

Every continuation returns "call this next", and a C loop in the runtime runs
it. It also covers cycle 4, but payload types differ per outcome, so the
runtime would need erased payloads or one thunk per type. Every producer and
consumer of an outcome would change at once: functions, calls, methods,
protocol witnesses, and handlers. That is the ABI of every effectful
`Callable`, with no useful intermediate state.

### C. LLVM `musttail`

`musttail` needs a call in tail position with a matching prototype. A resume is
not in tail position: the clone must be released, the clause may continue, and
cleanup runs afterwards. Making it so requires the heap stack of design A
anyway. Support also depends on the target and the LLVM version, and CI accepts
LLVM 14 and later. It could later serve cycle 4.

## Recommended design

Design A, using the outcome tag of design B only between the clause code of a
handler and its own loop. The public outcome ABI `{tag, value, request}` and
its tags 0 (completed), 1 (suspended), and 2 (aborted) do not change. Tag 3
(resuming) never leaves the loop that owns the clause.

### Dispatch loop

`loop(outcome, environment, pending, settled, root)` alternates between:

- **dispatch**, for an outcome of the computation. A matching operation calls
  the clause; any other operation leaves the handler.
- **settle**, for an outcome of clause code. Tag 3 pushes a pending resume and
  dispatches its outcome. Tag 1 leaves the handler without matching its own
  clauses, because a clause body runs outside its handler.
- **unwind**, for a completed or aborted outcome. It pops one pending resume
  and settles the result of its continuation. An abort skips continuations.

`settled` selects the first state. `root` marks the outermost entry, the only
one that turns an abort into the completed result of the `handle`.

### Frames and ownership

A pending resume owns, and its release drops in this order:

| Field | Ownership | On clone |
| --- | --- | --- |
| `copied` | Clone being resumed. Dropped when popped or when the handler suspends. | Always null |
| `request` | Original request, when the clause has nothing left to run. | Held: clones share one abandoned original |
| `environment` | Clause locals, and the request when the clause continues. | Cloned |
| `next` | Rest of the stack. | Cloned |
| `continuation` | Code that runs after the resume, or null. | Copied |

The suspended frame repeats the operation and borrowed arguments of its child,
then owns the child, the pending stack, and a reference to the handler
environment. Resuming it moves the stack out, so the stack has one owner at any
time. One clone operation preserves aliases, so all clause environments of a
clone still share that clone's handler environment.

### Invariants

- Each `resume` runs on its own clone. A clause can resume many times.
- A completed pop releases the copy, runs the continuation once, and then
  releases the original request. Cleanup therefore keeps its LIFO order and its
  count: once per clone and once per abandoned original.
- Copies are released when a suspension leaves the handler, newest first, as
  native unwinding did. A pending resume without a continuation leaves the
  stack at that point and releases its original request, so the `finally` of an
  abandoned original runs before the outer handler's clause. The walk stops at
  entries settled by an earlier suspension, so it costs one visit per resume.
- A suspended frame forwards its cleanup contexts with
  `sigil_effect_frame_transfer_cleanup_context`.
- `abort` discards every pending resume, including those that crossed a
  suspension. Before this plan, an abort after a suspension ended only the
  innermost level and ran the pending clause suffixes with the aborted value.
- A resume at the top level of a clause loop body is staged like any other
  clause resume: the rest of the iteration and the loop cursor wait in a pending
  entry. A resume nested in a branch of the loop body, or in a loop whose
  condition calls an effectful function, is staged the same way; iterations
  that do not resume run in place in the loop function.
- Clone and release use the existing worklist. Frame callbacks report children
  and never visit them.

## Implementation order

Each step adds its failing test first and keeps the effects suite green. All
steps are implemented; the programs in the first four rows of the table now
complete 200,000 iterations natively and 50,000 under ASan.

1. **Handlers inside effectful functions.** Run a handler from the dispatch
   loop when every clause is staged or is one terminal action, for scalar and
   managed results. Tests: `cps/propagation/test_stack_bounds.py`, with
   `finally` at 3, 50,000, and 200,000 iterations, an outer multi-shot
   handler, clause suffixes, aborts, and managed results.
2. **Handlers without an enclosing effect.** Use the same loop for a `handle`
   in `main` or another function without effects, then delete the whitelist
   and its private release list. Tests: `cps/flow/test_dispatch_stack.py` and
   the existing long-loop tests in `cps/flow/test_pure_calls_stack.py`.
3. **Every other clause shape.** Lower a clause `match` on literals to
   branches, run loops without effects in place, accept every pure value in a
   one-action clause, and delete the recursive runners. They also lost the code
   after a `resume` when a later operation suspended. A clause that the loop
   cannot run is now a codegen error. Tests:
   `cps/flow/clauses/test_dispatch_shapes.py`.
4. **Clause `finally`.** Attach the cleanup to the pending entry, so it runs
   when the entry is released: after its continuation, on abort, or with an
   abandoned stack. A continuation that resumes or suspends again passes the
   cleanup on. A protected resume always has a continuation, which keeps its
   entry in the stack when the handler suspends. Tests:
   `cps/flow/clauses/try_finally/test_dispatched_finally.py`.
5. **Synchronous clause loops.** Bound nesting when the computation itself
   loops under a clause that resumes inside a loop. The number of resumes is
   exponential unless branches exit early, so this has the lowest value.
   Implemented for a resume at the top level of the loop body, which is
   staged as a pending resume instead of a nested call. With one resume per
   clause run, the computation completes 200,000 iterations natively and
   50,000 under ASan. Tests: `cps/flow/clauses/loops/test_loop_stack.py`.
6. **Quiet body loops.** Make `<function>.effect.loop.N` branch back to its
   head when an iteration completes without suspending (cycle 4). This is
   independent of the handler work. Implemented: code after a branch, `match`,
   or optional access that performs runs in a join function, which reports a
   quiet iteration back to the loop instead of calling it. Tests:
   `cps/flow/test_quiet_loops.py`, with 200,000 iterations.

## Cost of forwarding

Every resume by an outer handler clones the suspended frame, including its
pending stack. Clauses that return their `resume` leave nothing in that stack.
When the clause has code after the `resume`, a loop that forwards an operation
on every iteration does quadratic work, before and after this plan: 1,000
iterations take about two seconds on the development machine and 4,000 exceed
40 seconds. Depth is no longer the limit there, time is. Sharing the stack between clones and copying
an entry only when it is popped would fix it, but clause environments would
first have to take the handler environment from the loop instead of owning a
reference to it. That change is not part of this plan.

## Out of scope

- Cycle 5 and any change to the effectful `Callable` ABI.
- Async Tasks (SEP-023), which will reuse the suspended frame.
- The quadratic cost above.
- Memory per pending resume: the original request stays alive until its resume
  completes, as the language requires for its `finally`.

## Verification

Run the gates in `AGENTS.md`, the codegen effect tests,
`tests/test_effect_runtime_depth.py`, and `tests/e2e/effects` after each step.
Depth regressions compare the exact output natively and under ASan, with leak
detection enabled.
