# Effects, Async, and Concurrent I/O Implementation Plan

This plan sequences the accepted SEP-022/023 designs and the proposed
SEP-040/041 designs. SEP-022 already has parser, analyzer, native multi-shot
frames, park/wake hooks, and a runnable example; synchronous lowering is still
being audited for valid compositions. Keep incomplete SEPs and
examples at their current availability until their own pipeline passes.

## Shared contracts

- SEP-022 owns typed effects, multi-shot continuations, deep handlers,
  `perform`, `resume`, `abort`, and `Callable[P, R] & {E}`.
- SEP-023 owns cold `Task[T] & {E}`, one-shot async Task resumption,
  `async`/`await`, `spawn`, `cancel`, `async fn main`, and shared awaiters.
- SEP-040 owns libuv, the FIFO scheduler, `std.io`/`std.net`, and their
  typed `IoError`/`NetError` operations.
- SEP-041 owns effect-set-pure generators exposing the existing `Iterator[T]`
  contract.
  It is independent of the executor and is not a prerequisite for async I/O.
- `IO` remains an ordinary effect declared by source code. `std` is the only
  newly reserved module root; `io.sl` and `net.sl` remain local modules.
- `Blocking` is a compiler-owned, non-performable effect inferred from
  `input()`. It remains visible through `Callable` values and imported helpers;
  async code rejects it while synchronous calls remain permitted.
- Backend C helpers stay in `src/runtime/`. No new Python dependencies;
  libuv is the justified native C dependency of SEP-040 only.

## 1. Continuations and effect checking (SEP-022)

### Synchronous continuation invariant

| Transition | Frame and locals | Due `finally` |
| --- | --- | --- |
| `perform` or effectful call | Suspend with live locals and owned cleanup; retain the original while the handler may resume it. | Do not run on suspension. |
| `resume` | Clone the suspended frame and retain managed captures; each branch owns its copy while heap aliases remain shared. | Run once when that clone completes or is discarded. |
| Return without resume or terminal `abort` | Release the original and any still-active clones after preserving a borrowed result. | Run once per discarded frame; completed branches are not undone. |
| `break`, `continue`, or fallthrough | Exit only the scopes being left; transfer any still-due outer cleanup to the next suspension. | Run exited scopes before the next statement or iteration; never run them again on frame release. |
| Propagation to an outer handler | Transfer the suspended request and its owned cleanup without executing the suffix. | Do not run early; the resumed or discarded frame runs it. |

The compiler currently uses both frame cleanup callbacks and cleanup contexts.
`sigil_effect_frame_clear_cleanup` clears only the callback, not pending
contexts. Keep those lifetimes distinct until tests demonstrate a shared
mechanism. Native/ASan probes live under `tests/e2e/effects/cps/flow/` and
`tests/e2e/effects/test_runtime_frames.py`; test completed clones, abandoned
originals, managed captures, and nested cleanup order.
Frame graph cloning preserves aliases within one clone: the handler environment,
cleanup context, and continuation refer to the same cloned frame. Separate
resumes still get independent frames. The runtime keeps clone mappings only for
the duration of one clone operation, with a separate mapping per thread.

### Delivered in the SEP-022 worktree

The grammar and analyzer cover typed effects, `Blocking`, effectful `Callable`
values, and explicit bodyless operation signatures. Native CPS covers deep
handlers, multi-shot ownership, `Result` recovery, recursion, cleanup, and
scalar and managed operation values. Frame park/wake hooks are available for
SEP-023. The authoritative synchronous contract remains
[SEP-022](../proposals/022-effects.md); syntax for protocols also belongs to
[SEP-017](../proposals/017-protocols.md).
The analyzer rejects `return` inside any `finally`, including pure functions,
and rejects handler-clause `abort` there. Returning from a local function
declared in `finally` remains valid.
Synchronous cleanup permits transitive `Blocking` calls without suspending an
effect continuation. Native/ASan coverage includes pure assertions, matches,
loops, and nested `try/catch` in `finally`, with cleanup on resumed clones and
discarded originals.
The analyzer rejects `Iterator[T]` loops in `finally`: a `PipelineError` cannot
replace a completed or discarded frame's result. Direct collection, range, and
string loops remain available. A `try` expression in cleanup requires an
exhaustive catch within that cleanup; nested functions have separate contexts.
Generic protocol operation results now preserve their witness across multi-shot
resumes. Synchronous `try/catch` in a cleanup loop runs for every due frame,
including `break` and `continue`. Generic effectful functions can suspend and
return a specialized scalar or managed argument across multiple resumes. The
protocol witness adapter maps effectful `Self` and `Option[Self]` results across
resumption, including generic class implementations. Operation arguments use
the declared ABI and release temporary managed conversions after frame capture.
The ordinary backend represents `complex` by pointer and lacks TypeOps for
nested `Option[complex]`; these values are excluded
from CPS until a clone-safe by-value representation exists.

### Synchronous closure matrix

This matrix defines a finite regression gate, not a proof that every AST
composition is supported. Keep SEP-022 partial while a semantically valid
composition with a supported value ABI still fails lowering.

| Boundary | Required native/ASan evidence | Coverage or remaining audit |
| --- | --- | --- |
| Suspend, resume, discard | Zero, one and multiple resumes; borrowed managed locals and shared aliases; discarded original | `tests/e2e/effects/test_frames.py`, `test_ownership.py`, `cps/flow/test_loops.py` |
| Handler propagation and abort | Unmatched operation to outer handler, clause-originated perform, abort after a completed clone | `cps/propagation/`, `cps/flow/test_cleanup_scopes.py` |
| Scope exits | Nested `finally` on return, break, continue and later suspension; cleanup order and no duplicate execution | `cps/flow/test_try_catch.py`, `cps/flow/clauses/try_finally/`; shared handler and continuation frames preserve scalar and managed writes per clone across outer propagation. |
| Catch and cleanup | Managed errors, nested catch/finally, pure and `Blocking` cleanup, loop exits | `cps/flow/test_cleanup_scopes.py`, `cps/flow/clauses/try_finally/` |
| Discarded results | Standalone call and perform with owned scalar, `Option`, `Result`, tuple and protocol payloads, in function and clause paths | `cps/calls/test_calls.py`, `cps/flow/clauses/calls/`, `cps/flow/branches/test_arms.py`; audit remaining payload/path pairs |
| Generic specialization | Scalar and managed results, nested generic calls, generic locals and cleanup, more than one specialization | `cps/calls/test_calls.py`; audit generic operation arguments and clause-local values |
| Dispatch and construction | Direct and indirect callable, method and protocol witness, constructor and omitted defaults | `cps/classes/`, `cps/flow/expressions/test_defaults.py`, `cps/calls/`; forward constructor signatures and omitted effects covered in `tests/analyzer/test_effect_regressions.py` |
| ABI boundary | Unsupported `union` and `complex` operation results fail at codegen, including nested `Option`, `Result` and tuple | `tests/codegen/test_effects.py`, `cps/returns/test_complex.py`; audit specializations and unsupported captures |

Release requires all listed audits to have either native/ASan regression
coverage or a documented, separately owned general ABI restriction; all known
valid supported-ABI failures must be fixed. Run the full gate below after the
last code change. This matrix does not narrow the language contract.

### Frame traversal depth

Generated frame `retain` and `release` callbacks defer their children to the
runtime through `sigil_effect_frame_defer_clone` and
`sigil_effect_frame_defer_release`. The clone or release that invoked the
callback finishes that work before it returns, payload children before the
ancestor, so frame chains do not grow the native stack and a cleanup may run
another handler safely. Hand-written C callbacks that visit children directly
stay bounded by the native stack; `tests/test_effect_runtime_depth.py` covers
both forms.
Effectful body loops still emit one native frame per iteration, so unbounded
iteration counts remain a stack limit outside this gate. The
[stack-bounded dispatch plan](2026-12-15-effects-stack-bounded-dispatch.md)
tracks that work.

### Remaining release work

1. Audit semantically valid synchronous compositions against native and ASan
   coverage. For each rejected shape, add a failing case before widening CPS
   normalization and its emitter. Handler loops with an outer `perform` and
   `resume` nested in the same `if` are covered by
   `tests/e2e/effects/cps/collections/boolean/test_handlers.py`, including
   propagation, multiple resumes, cleanup, and long loops. Keep the pure
   function ABI unchanged.
2. Enforce a codegen error for values the existing backend cannot represent
   safely; never emit an executable `unsupported_effect` stub. In particular,
   `union`, including within `Option`, `Result`, or tuples, currently has only
   integer-literal payload lowering, not managed variant ownership or a uniform function-return annotation. Full `union`
   support is separate from this synchronous effects gate (SEP-016).
3. Verify borrowed/owned transfer, cloned locals, shared heap aliases, outer
   propagation, and once-per-frame cleanup for each new transition, including
   `break`, `continue`, normal fallthrough, `return`, and `abort`. Use
   `tests/e2e/effects/cps/flow/` and `tests/e2e/effects/test_runtime_frames.py`.
   Handler-clause loops that resume synchronously must not grow the native
   stack; keep the long-loop regressions in `cps/flow/clauses/test_loops.py`.
4. Run Ruff, `tests/test_examples.py`, focused native/ASan partitions, the fast
   suite, touched-module mypy comparison, and `uv run pytest tests -q`. A
   timeout is not a pass. The Forgejo gate must report zero skipped effects
   tests; a skipped ASan partition is not a pass. Only set SEP-022 to
   `implemented` after the supported synchronous contract passes end to end;
   async Task coverage belongs to SEP-023.

## 2. Task types and a deterministic scheduler (SEP-023)

**Surface:** parser/analyzer type syntax, `Callable` signatures, Task runtime
frames, `src/codegen/`, main-entry lowering, and CLI result handling.

1. Write type/parser tests: `async fn f() -> T & {E}` returns a value of
   `Task[T] & {E}`; `fn make() -> (Task[T] & {E})` returns a Task while
   `fn make() -> Task[T] & {E}` is an effectful factory. Reject `await` outside
    async and any direct or indirect `Blocking` effect inside async, including
    an imported helper passed through `Callable`. Reserve `Task` as
    compiler-owned type name, not a lexer keyword. `print()` remains the
    documented synchronous exception; foreign blocking calls are out of scope.
    Construct a lazy adapter in a separate helper and pull it from an async
    Task: an effectful callback must be rejected at construction, even when
    the later consumer sees only `Iterator[T]`. Construct a derived class whose
    omitted `super(...)` evaluates a parent default calling `input()`; reject
    construction in async code, including through a base-typed helper. Also
    reject an omitted ordinary function argument whose default calls `input()`,
    while accepting a supplied safe argument. Reject async construction with
    either a concrete or selected inherited field initializer that calls
    `input()`, even if `new` overwrites that field. A pure redeclaration replacing
    that initializer must not inherit `Blocking`. Reject `Answer {}` in async
    code when its omitted field defaults to `input()`, but accept
    `Answer { text: 'ready' }`. Reject a local decorator calling `input()` when
    its declaration executes in async code, and reject invoking an effectful
    decorated Callable there even if its application ran before the executor.
    For `async fn work(x: string = input())`, reject `work()` inside async code
    even when its Task is never scheduled; accept `work('safe')`. Keep default
    effects immediate and body effects latent. Test imported and Callable-held
    aliases so omitted defaults cannot lose `Blocking`. Decorate a function
    whose `text` default calls `input()` with a pure returned Callable; reject
    `decorated()` in async, including through an alias, but accept
    `decorated(text='ready')` after module-level decorator application.
2. Implement cold Task creation and
   `spawn(task: Task[T] & {E}) -> (Task[T] & {E}) & {E}` / idempotent
   `cancel(task) -> None`. A deterministic in-memory FIFO queue proves that
   `spawn` schedules once, `await` schedules a cold Task, and multiple awaiters
   receive the cached result using Sigil's existing retain/release rules. A
   type test must check `E` at the scheduling site, preserve `E` on the returned
   handle through repeated `spawn`, and reject assigning it to pure `Task[T]`.
   A native test must drop a never-scheduled Task: its body never runs, and its
   managed captures are released.
3. Test cancellation of a shared Task vs cancellation of one waiter; verify
    no implicit `Result` wrapping, deterministic cleanup, and refusal to run an
    effectful Task without a compatible handler. Complete an effectful Task
    under a handler, then statically reject awaiting its cached result outside
    that handler. Ordinary Task `await` wake-ups are one-shot; two `resume`
    calls under an async handler must instead clone two delimited branches,
    each with its own awaits, handler context, and cleanup. The public Task
    completes once after the handle joins them.
    Reject `spawn` outside an active async executor. Test that a handler waits
    cooperatively for its spawned children and abort or cancellation of the
    enclosing Task cancels and joins them before releasing its frames. Cover a
    `finally` around `perform` that spawns a child when the original frame is
    discarded: normal exit joins that child, and abort or cancellation cancels
    it. A child spawning another child during cleanup must also be joined
    before the handler releases its context.
4. Lower `async fn main` to an executor-owned entry, retaining existing
   synchronous `main`. Preserve the existing `PipelineError` boundary and
   prepare the async entry for the `IoError`/`NetError` types in SEP-040. Add
   native CLI tests for `async main` returning `None`, `int32`, `Ok(None)`, and
   `Err(PipelineError)`: assert status and error code/message on stderr. Keep
   spawned child lifetime bound to completion of the entry Task. Test that an
   unawaited child returning `Err` still releases its payload without failing
   an `Ok` main; only an explicitly awaited/propagated `Err` changes main's
   result. Do not claim the native async I/O example runs until step 3 below
   exists. Test cancellation of main through an awaited cancelled Task: cancel
   and join remaining children, including descendants, wait for cleanup, and
   exit nonzero without converting cancellation to `Err`.

## 3. Reactor and standard modules (SEP-040)

**Surface:** `src/runtime/` C helpers, codegen declarations and ownership,
`src/main.py` native linker, module resolution (`src/module_graph.py`,
analyzer symbols), `tests/cli/`, and `tests/e2e/`.

 1. Add platform tests for `import std.io` and `import std.net`, including
    precedence over local module paths while leaving `import io` and
    `import net` local. Map `IoError` and `NetError` to stable string
    code/message records; do not leak platform-specific status values. Extend
    the async `main` Result boundary to both error types with nonzero exit on
    `Err`, matching `PipelineError`. Add native CLI cases returning
    `Err(IoError)` and `Err(NetError)`; assert nonzero status and each stable
    code and operation-context message on stderr.
2. Add libuv integration: Task code runs on one loop thread; callbacks enqueue
    ready Tasks; DNS/file helper workers never invoke Sigil code. Copy or freeze
    `io.write_file` input at scheduling and admitted `net.write` input at
    admission (scheduling attempts admission; rejected writes take no snapshot);
    retain each snapshot through its completion callback, even after
    cancellation. Before adding file I/O, prove a safe-open strategy on Linux,
    macOS, and Windows that cannot strand a worker if a path becomes non-regular
    between checking and opening it. A pre-check plus `uv_fs_open`/post-check is
    insufficient; Windows lacks `UV_FS_O_NONBLOCK`, and `uv_cancel` cannot stop
    a running file request. TCP client operations, timers, stdin, files, and
    DNS each need a positive native completion test and a negative `Result` test.
    For representative native failures on each platform, assert the exact stable
    error code and operation-context message (for example, missing file as
    `not_found`), not merely `Err` or a platform-specific code.
    Listening/accepting TCP connections are not public APIs here; use a
    loopback server fixture.
3. Exercise two concurrent reads on one stream, two writes submitted in order,
   and two pending `io.read_line()` calls. Assert FIFO, disjoint bytes, and
   sticky EOF. Positive `net.read` counts return 1 through `count` available
   bytes without waiting to fill the request; buffered bytes precede EOF.
    `net.read(stream, 0)` returns `Ok(Some([]))` unless EOF was already observed;
    local close overrides EOF with `closed`. For stdin, test empty lines as
    `Some('')`, stripped line endings, and malformed UTF-8 replaced with
    `U+FFFD`, as well as FIFO and sticky EOF. Cancel the first pending stdin
    reader after partial input, then finish the line: the next active reader
    receives the whole line. With no active reader, a later reader receives it.
    Also close stdin after partial input with no newline: that next reader
    receives `Some(line)` once, followed by sticky `None`.
4. Saturate a stream's finite write queue: excess writes return stable
   `backpressure` without accepting bytes. Assert queued-write cancellation
   frees capacity and mutating a caller's list after admission cannot change
   queued bytes. A single write larger than the native queue limit must
   succeed via ordered internal chunks without user splitting, while a second
   oversized snapshot is rejected with `backpressure` until the first ends.
   Assert one Task's full success or a typed error after possible partial
   sends, with bounded native chunks and snapshot release on cancellation.
   After `net.close` is scheduled, reject new calls, drain accepted writes,
   fail pending reads with `closed`, and release native resources even after a
    failed write. Assert close reports the first failed or cancelled accepted
    write in FIFO order, otherwise a native close failure or `Ok(None)`, and
    repeated closes report the same result. Cancel an accepted chunked write
    while close is pending: later chunks stop, the write Task has no Result,
    and close returns `net_failure` for incomplete drain at that write's FIFO
    position. Cancel a pending close with an accepted, incomplete write: the
    write Task is cancelled, later chunks stop, and buffers and the native
    handle stay alive until their final callbacks. A later close reports
    `closed`, as do other pending closes. Test cancellation without
    use-after-free. Main and
    handler cancellation must await native callbacks before releasing their
    frames. Track user aliases separately from internal I/O and native holds:
    drop the last user alias while a read waits for a silent peer and a write
    is incomplete. The read gets `closed`, the write Task is cancelled, and
    callbacks release resources before loop shutdown. A scheduled explicit
    close continues draining after the last user alias drops; only awaiting it
    exposes the drain result. Neither `net.write` nor `net.close` guarantees
    delivery to the peer after local libuv/OS completion.
5. Verify mutation of a caller's `list[byte]` after scheduling `io.write_file`
   cannot change file contents, including when cancellation leaves a worker
   active. Verify `io.write_file` may leave a partial file on failure, `sleep(0)`
   fairness, and no busy-spin when only pending I/O exists. Cancellation is
   never silently mapped to `Err`. Pass runtime-computed negative durations to
   `io.sleep`, negative counts to `net.read`, invalid ports and empty hosts to
   `net.connect`, empty hosts to `net.resolve`, and empty paths to both file
    operations; assert the matching typed `invalid_argument` errors. Permit
    existing or newly created regular files, but reject directories,
    FIFOs, devices, sockets, and symlinks to non-regular files with
    `invalid_argument` without a blocking open; validate the opened handle after
    path races. Use controlled replacement during opening, including between
    check and open if a pre-check is used: replace a regular target with a
    platform-specific special path and assert `invalid_argument`
    and bounded worker/`async main` shutdown on each platform. Hold a DNS worker
    in flight, cancel its Task, then allow its callback: cancelled code must not
    resume, and frame/buffer lifetime must extend through callback cleanup.
6. Update the CLI's C linker flags (currently `cl.exe` receives `-o` on
   Windows), libuv discovery/packaging, and Forgejo CI runners for Linux,
   macOS, and Windows. Native tests must compile and run on all three before
   promoting SEP-040 or claiming cross-platform support. CI must exercise
   overlapping real TCP and timer waits as well as stdin/file/DNS paths. Hold
   a loopback read pending and assert a timer Task completes before the server
   sends data; completion of both operations alone does not prove overlap.
    Record the executor thread and assert Task continuations after file and DNS
    callbacks run there, never on a libuv worker, on all three platforms. Do
    not promote SEP-040 until the path-race and DNS-cancellation gates pass on
    Linux, macOS, and Windows.
7. Update `docs/examples/04-expert/21-async-await.sl` to an executable
   `async fn main`, check its exact native output, and remove its strict
   parser/semantic/codegen xfails only as each stage works.

## 4. Generators (SEP-041, independent delivery)

Write failing parser/analyzer/native tests for `yield`, `yield from`,
`Iterator[T]` return types, `next` and `for` consumption, EOF, delegated
`PipelineError`, and release before exhaustion. Verify bare `yield` is valid
only for `Iterator[None]`; bare `return` ends a generator, while `return value`
is rejected. Prove that calling a generator does not execute its body before
the first pull; alternate pulls through two aliases and assert they advance
one shared cursor. Reuse SEP-028's cursor and ownership semantics. Reject
`yield` and `yield from` inside a `finally` block of the same generator so
cleanup cannot suspend on last-alias drop. Reject `async fn` with `yield`,
user-declared effects, and transitive `Blocking` in generators until an
effect-bearing Iterator contract is designed. Confirm `print()` remains
allowed but may block a Task that pulls the iterator. Test `yield from` with
a pure lazy adapter and reject effectful callbacks before its iterator can
reach a generator. Keep `21b-generators.sl` strict xfail until native execution
passes.

## Verification and release gates

- Run `uv run ruff format --check ./src`,
  `uv run ruff check ./src ./tests`,
  `uv run pytest tests -q -m "not e2e and not performance"`, and
  `uv run mypy src` per `AGENTS.md` after each stage; compare mypy errors in
  touched modules against its known baseline.
- For grammar changes run `uv run pytest tests/test_examples.py -q` and keep
  incomplete examples under `xfail(strict=True)` at the failing stage. The
  parse gate parses examples without resolving imports; move an example to
  `SEMANTIC_FAILURES` when syntax works but its builtin module is unavailable.
- Run native end-to-end tests per implementation stage and the full platform
  matrix for SEP-040. A green Linux check alone cannot close a
  Linux/macOS/Windows contract.
- Promote proposal `implemented:` dates and user-guide availability only when
  parser, analyzer, LLVM, native execution, and applicable platform tests pass.
