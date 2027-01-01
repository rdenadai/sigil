---
sep: 123
status: implemented
proposed: 2026-12-29
approved: 2026-12-29
implemented: 2026-12-31
superseded-by:
categories: [fundamentals, type-system, errors, concurrency]
depends-on: [007, 013, 018, 022, 023, 025, 040]
related: [014, 024, 028, 041, 046, 047, 082, 093, 120]
---

# Dependency Injection and Managed Resources

> **Status:** implemented on 2026-12-31 in the native compiler, tests included.
> Shared fixtures of `conftest.sl`, table rows and explicit cases belong to
> [SEP-122](122-unified-test-api.md) and are refused until it delivers them.

**Guide:** [Dependency injection](../lang/02-intermediate/12-injection.md). **Example:** [`42-injection.sl`](../examples/02-intermediate/42-injection.sl).

## Motivation

A function may need a database connection for one call. A property test
needs a fresh connection for each input, including each attempt to shrink
a failure. In both cases someone must acquire it, share it with the right
consumers, and release it even if a later acquisition fails.

Use one explicit `@inject` attribute for ordinary functions, providers and
tests. Ordinary functions supply values. A function returning `Resource[T]`
loans a value for the duration of the call and retains the state needed
to release it. There is no process-wide container or lookup by type.

## Complete examples

### Sharing a provider and overriding one parameter

```sigil
fn base() -> int32:
    print('base')
    return 10

@inject(base)
fn doubled(base: int32) -> int32:
    return base * 2

@inject(base, twice=doubled)
fn score(base: int32, offset: int32, twice: int32) -> int32:
    return base + twice + offset

fn main() -> None:
    print(score(2))
    print(score(2, twice=5))
    print(score(2, base=7))
```

Expected stdout, in order:

```text
base
32
base
17
base
29
```

The first call evaluates `base` once for both edges. In the second call
the override prunes `doubled`. In the third, the explicit 7 supplies only
the direct `base` parameter. The provider for `twice` still requests its
own `base` from the graph. To replace both, pass both arguments explicitly.

### A managed value with no fallible operations

```sigil
fn basket() -> Resource[list[int32]]:
    let items: list[int32] = []
    print('open')
    yield items
    print('close')

@inject(cart=basket)
fn count(cart: list[int32], item: int32) -> int32:
    cart.append(item)
    return int32(cart.len())

fn main() -> None:
    print(count(7))
    let mine: list[int32] = []
    print(count(8, cart=mine))
    print(mine.len())
```

This prints `open`, `close`, `1`, `1`, `1` on separate lines. The first
result becomes visible only after cleanup. The second list belongs to the
caller. No provider runs for it. `len` produces a detached scalar.

### Acquisition and release errors

```sigil
import std.files.fs as fs
from std.files.io import File, IoError

fn source() -> Resource[File, IoError]:
    let file = try fs.open('input.txt')
    yield file
    try file.close()

@inject(source)
fn read_input(source: File) -> Result[string, IoError]:
    let text = try source.read_text()
    return Ok(text)

fn main() -> None:
    match read_input():
        Ok(text) => print(text)
        Err(_) => print('io error')
```

With `input.txt` containing exactly `abc`, a successful run prints `abc`.
A missing file prints `io error` without running the body or calling close.
A read error still runs close. The file API must establish that reading
returns an independently owned string and does not retain the receiver.
See [Loans and escape checks](#loans-and-escape-checks).

### An asynchronous scope

```sigil
async fn acquire() -> int32:
    return 21

async fn release(value: int32) -> None:
    print(value)

async fn ticket() -> Resource[int32]:
    let value = await acquire()
    yield value
    await release(value)

@inject(ticket)
async fn twice(ticket: int32) -> int32:
    return ticket * 2

async fn main() -> None:
    print(await twice())
```

Expected output is `21` followed by `42`. Starting the consumer task runs
acquisition. Creating a cold task alone opens nothing. Returning a scalar
permits the caller to use that value after release.

## Interfaces

Add `injected_function` as a top-level alternative in
[sigil.ebnf](../../src/parser/sigil.ebnf). The companion SEP-122
adds the test target using the same attribute production.

```ebnf
injected_function = injection_attribute, [ "export" ], function_declaration;
injection_attribute = "@", "inject", lparen, injection_binding,
                      { comma, injection_binding }, rparen, newline;
injection_binding = identifier, [ equal, qualified_name ];
resource_return = "Resource", lbracket, type, [ comma, type ], rbracket;
```

`resource_return` refines the existing generic type syntax only in the
direct return annotation of a module function. Resolve an existing user
type or alias named `Resource` first. A shadowed builtin requires renaming
the local binding before opting in. No lexer keyword is added.

`@inject(db)` means `@inject(db=db)`. To name an imported provider use
`@inject(db=storage.open_db)`. Resolve the right side where the declaration
is defined, before introducing its parameter names. Only references to
specific module functions are valid. Reject calls, strings, method values,
runtime-selected factories and implicit matching by parameter name alone.

Follow [SEP-014](014-decorators.md) for an existing user decorator named
`inject` on a function. Give the existing binding priority and report
ambiguous provider uses with a suggestion to alias the decorator. Tests
recognize only compiler attributes. A resource declaration cannot be
wrapped by an ordinary decorator. In the initial version, reject stacking
ordinary decorators on injected functions. Frameworks may register the
projected callable explicitly.

### Value and resource providers

| Declaration | Injected parameter | Runner responsibility |
| --- | --- | --- |
| `fn p() -> T` | `T` | Call once and drop the cache entry after use |
| `fn p() -> Result[T, E]` | `Result[T, E]` | Pass the result as data |
| `fn p() -> Resource[T]` | `T` | Acquire and release once |
| `fn p() -> Resource[T, E]` | `T` | Acquire and release, propagating `E` |
| `async fn p() -> T` | `T` | Await the provider once |
| `fn p() -> Task[T]` | `Task[T]` | Pass the task as data |
| `async fn p() -> Task[T]` | `Task[T]` | Await the outer task only |
| `async fn p() -> Resource[T, E]` | `T` | Await both phases in an async scope |

The same asynchronous rule applies to infallible resources and ordinary
async providers. Await exactly the layer introduced by an `async fn`
declaration. Preserve that declaration flag in exported provider metadata
and across import aliases. [SEP-023](023-async-await.md) gives the two
forms the same callable type, so type identity alone cannot decide this.
A provider producing a `Result` never implicitly unwraps it. Use a fallible
resource to short-circuit the consumer. A fallible
resource with no finalizer may simply end after its yield.

`Resource` is a compiler-recognized provider signature. It has no public
constructor, runtime container, implicit conversion to `T`, or user-callable
`next`. Reject a direct call, a first-class reference to a managed provider,
nested `Resource` types, fields, aliases, parameter types and local values
of this builtin. Acquisition is legal only through an injection edge.
An ordinary provider remains callable under the usual rules.

### Function and call contracts

- Initially support concrete, fully typed, module-level declarations.
  Reject `main`, methods, externs, lambdas, reloadable declarations,
  generators as consumers, unresolved generics and variadic signatures.
  Injected parameters cannot have defaults. Other parameters retain their
  [SEP-007](007-functions.md) defaults, except that no default may read or
  capture an injected parameter. Reject such references at the declaration
  even if a caller supplies an override. For example, `n: int32 = base + 1`
  is invalid when `base` is injected. Defaults run before acquisition and
  before a cold task is created. Every parameter of a provider used
  in a graph must itself have an explicit injection binding. Reject an
  implicit argument even if a default would otherwise supply it.
- Match provided and requested types exactly after alias resolution.
  Reject `None` payloads, duplicate targets, unknown or unused bindings,
  inaccessible providers, mismatches, dependency cycles and incompatible
  effects during analysis. Check all edges even when a caller overrides
  every input. Exported functions keep their private providers private.
- The callable signature removes injected slots and preserves the order
  of other parameters. Positional arguments bind only to remaining slots.
  A direct named call may additionally supply an injected slot by name.
  Preserve ordinary argument evaluation and defaults before acquisition.
  An explicit override bypasses that edge and its cleanup. The caller owns
  the override. Never install it as an ambient replacement.
- A `Callable` conversion exposes only the projected signature, including
  all possible effects. Overrides require a direct named function call.
  The compiled entry point is a wrapper. Its private body receives all
  parameters. Export the projected entry and a direct-call entry accepting
  an override mask and the supplied values in parameter order. The latter
  is compiler-only. Use the same argument evaluation order for both.
  Overriding a provider never weakens the public error or effect
  contract. Existing calls to an undecorated function retain their meaning.
- Source preconditions run after injection and before entering the body.
  Check body postconditions before releasing loans. A fallible wrapper
  could bypass a precondition or replace a successful postcondition result.
  Until the verifier models that wrapper, reject explicit function contracts
  on fallibly injected consumers and reject strict proofs over unmodeled
  injection. Never assume a skipped provider succeeded.

## Resolution and lifetime

Each invocation starts a fresh scope, with one exception: automatic
dependency edges inside that scope share the same graph. An ordinary
explicit call to another injected function starts a new scope, including
recursive calls. No task-local or global cache is consulted.

1. Evaluate supplied arguments in language order. For async calls store
   the arguments under the normal cold task rules of [SEP-023](023-async-await.md).
2. Skip overridden edges. Traverse remaining roots left to right in
   attribute order, resolving dependencies depth first in the same order.
   Resolve imports to declaration identity so two aliases share one node.
3. Cache a value only after successful acquisition. A completed dependency
   stays live until the outer scope exits. A node with no remaining path
   from a root never runs. Acquisition is sequential even for async nodes.
4. At each successful handoff install the release action before exposing
   the value or observing cancellation. Enter the body only when all
   roots have succeeded.
5. Hold the outcome until all acquired nodes have unwound in reverse
   completion order. Release ordinary value caches at their place in the
   same order. A dependent may still use its dependencies in cleanup.
   Invoke each managed release once, even for shared nodes.

A call that overrides all injected parameters still follows the same
type checks but can omit its empty scope. A provider calling a consumer
explicitly is a normal function call. Only static injection edges participate
in cycle detection.

### Handoff and failure boundaries

Classify resource declarations before inferring an ordinary generator.
Require exactly one syntactically top-level `yield value` in the provider.
Every successful setup path must reach it once. Its type must satisfy
`T`. Forbid nested handoff, loops around the handoff, `yield from`, success
returns, and transfers across a surrounding `try`, handler or `finally`.
Nested functions keep their own semantics. The suffix may be empty.
Normal completion of the suffix means successful release.

A `Resource[T, E]` may use `try` with compatible failures or explicitly
`return Err(e)` on either side. Check each half as fallible code with error
type `E`. `Resource[T]` requires all errors to be handled locally. Normal
[SEP-018](018-result-and-try.md) rules prohibit discarded results. Failure
before the handoff never executes that provider's suffix. Its author owns
rollback of partial work. A tracked obligation requiring async release
must reach handoff immediately after acquisition. Reject a pending such
obligation across another suspension, early exit or fallible operation.
For example, split `await connect()` and `await initialize(conn)` into two
providers. The first yields the connection immediately and closes it in
its suffix. The second borrows the connection, initializes it and yields
the initialized view. Failure or cancellation in the second provider
unwinds the first. An acquisition primitive must either cancel without
transferring ownership or deliver a successful result to the scope for
registration, even if cancellation races with completion. Reject an
unproven acquisition contract. There is no suspension between evaluating a
successful handoff value and registering its cleanup.

### Loans and escape checks

The provider owns a managed value until release. Its suffix can access
the original binding. The consumer borrows it. A shared provider can
supply several uses of a borrowed value but cannot duplicate a move,
an affine capability or a finalizer. [SEP-025](025-linear-types.md)
checks local obligations. Injection additionally requires tracking loans
through aliases. Reference counting alone cannot keep a closed file usable.

For the initial implementation:

- Preserve a loan origin on each identity-bearing value reached via a
  managed slot, including aliases, extracted references, aggregate fields,
  closures, protocol conversions and task captures. An ordinary provider
  must return a value independent of its managed loans on every path,
  including automatic use, direct calls and conversion to `Callable`.
  To supply a dependent view, declare `Resource[View]` and yield the view
  with an empty suffix. Preserve the upstream loan through every use.
  Only the owner releases the underlying resource.
- By-value numbers, booleans and independently owned copies can escape.
  A copied handle or reference to shared storage still has its origin.
  Prove independence rather than relying on a cast. Track both success
  and error payloads. A return, global store, escaping callback, worker
  message or longer-lived container that would retain a loan is rejected.
  Mutating the resource during the loan is allowed if retained values
  outlive that storage. Reject a transfer of responsibility for closing
  it or calls marked `@finishes` on a borrowed binding.
- Propagate non-retention, result alias and consumption summaries through
  direct calls and imports. Unknown callees, FFI and dynamic dispatch
  require a proven contract or a diagnostic. A trusted standard operation
  such as list length or file read needs an audited summary. Default to
  rejection on missing evidence. Track captures in pending tasks too.
- A child using a loan must be proven finished before release, including
  on error and cancellation. Start conservatively with direct awaited
  operations that cannot outlive the scope. Reject detached or shared
  work that could keep the loan. Apply the same body checks on overridden
  calls so correctness never depends on which call site is chosen.

A reference passed by a plain value provider has ordinary ownership.
Injection cannot prevent a provider author
from misusing a resource through an untracked external alias. Restrict
managed handoffs to values owned by the provider or borrowed from an
earlier live dependency. Never transfer an upstream release obligation.

## Error handling

Compute all reachable setup and release errors before emitting a call.
For a fallible graph require the outer function to return `Result[R, F]`,
where `F` accepts each error via ordinary `try` conversions. This includes
[SEP-120](120-closed-error-sets.md) sets. The wrapper does not add a second
`Result`. A test has a runner boundary instead and records provider failures
with the responsible phase. Check nested automatic providers in the
root plan. Each ordinary injected provider must also satisfy the public
contract on its own. Its declared `Result` payload remains data on an
automatic edge. Failures acquiring or releasing its dependencies belong
to the root plan. To pass a plain value from a fallible chain, use
`Resource[T, E]` with an empty suffix if no local cleanup is needed.

| Execution | Observable result |
| --- | --- |
| Acquisition fails | Skip remaining setup and body. Return the acquisition error after unwinding acquired nodes. |
| Body succeeds, all releases succeed | Return the original value. |
| Body succeeds, a release fails | Drop the success payload and return the first release error in unwind order. |
| Body returns an error | Preserve it, even if one or more releases fail. |
| Cancellation delivered to the owner | Finish eligible releases and publish cancellation. Record concurrent errors as secondary. |
| Recoverable test assertion | Preserve the assertion and report any secondary failures separately. |

Attempt remaining releases after each recoverable failure. Report secondary
errors in occurrence order with provider, phase, location and error type.
Use a bounded runtime diagnostic on stderr for programs and the runner's
separate failure channel for tests, including JSON mode. Avoid invoking
user formatting during unwind. Drop discarded payloads exactly once.
The initial API exposes one typed primary error to program code. A
diagnostic cannot be used to recover secondary errors programmatically.

There is no guarantee of completing cleanup after a process kill, hard
abort, fatal trap or executor shutdown that forcibly stops execution.
Keep ordinary assertion aborts in production. Resource scope does not
convert a panic, a failed contract or a cancellation into an `Err`.

### Diagnostics

```sigil
@inject(source)
fn size(source: File) -> int32:
    return 1
```

With `source` from the file example, report at `@inject(source)`:

```text
provider 'source' can fail with IoError during setup or release
'size' must return a Result whose error type accepts IoError
```

For a cycle show the full declaration path, for example
`service -> database -> config -> database`. For an escape such as
`return Ok(source)`, point to the return, the originating injection
and its release boundary. Diagnose type, effect and lifetime errors
under `--check` without acquiring resources.

## Effects, concurrency and cancellation

Compute the union of effects across reachable setup, body and release,
including indirect calls and the compiler-inferred effects of
[SEP-046](046-pure-functions.md). Check purity on the entire wrapper.
A provider may handle effects internally.
Initially reject unhandled user effects across the scope boundary to
avoid copying a live frame through multi-shot `resume`. Do not allow a
continuation, including one captured through an enclosing handler, to
duplicate or abandon a live resource frame. Reject any unproven case.
A synchronous scope may block and must expose inferred `Blocking` under
[SEP-022](022-effects.md). A synchronous root cannot inject an async node.

An async root can inject async providers and nonblocking synchronous
providers. Reject any reachable `Blocking` in either phase, including
inside a sync helper, even when one caller supplies an override. A test
needing async acquisition or cleanup uses the executor even without a
visible `await` in its body. It follows the same restriction. A synchronous
test can still use a blocking provider. No implicit thread offload.

An async release is a separate runner or wrapper state, with its own
awaitable work. It never emits `await` inside an ordinary `finally`.
[SEP-023](023-async-await.md) rules for source `finally` remain intact.
A request for cancellation takes effect only at a suspension point under
SEP-023. A synchronous unwind introduces no suspension. A pending request
without subsequent delivery leaves the outcome intact. Waiting for
unfinished cleanup can suspend the owner and deliver cancellation.
After delivery, stop scheduling acquisitions, settle in-flight acquisitions
and register every completed handoff atomically.

Drain all loan-using work before release, including on cancellation. A
request to stop a child does not prove that it has stopped. Run releases
serially in an executor-owned cleanup phase outside any cancelled task
group. [SEP-093](093-groups-of-tasks.md) prevents new work in a cancelled
group from starting. Keep the scope and its group pending until this phase
finishes. Repeated owner cancellation cannot interrupt it. Keep all release
work attached to that phase, including during executor shutdown.

Publish once after the barrier. Delivered owner cancellation takes priority
over an earlier body or setup error, which remains a secondary diagnostic.
If only a release task was cancelled, record interrupted cleanup and attempt
remaining releases. Preserve an earlier primary failure, otherwise publish
cancellation. In the absence of either cancellation, apply the error table
above. Never expose success while cleanup can still use a dependency.

Ordinary cancellation of an individual waiter does not cancel a shared
target. Cleanup belongs to the target. A cold task dropped before start
owes no release. An acquisition that never cooperates or a release that
never completes can delay exit. The test runner's hard deadline may stop
the process and report incomplete cleanup. This needs explicit support in
[SEP-040](040-concurrent-executor-and-async-io.md), including shutdown.
Do not ship async providers until cancellation and shutdown tests pass.

## Test and HTTP boundaries

The companion SEP-122 supplies test-only name lookup,
discovery, per-trial isolation and failure reporting. Every table row,
explicit input, draw, replay and shrink attempt that enters the body owns
a new graph. Neither filters nor discovery acquire the selected test's
dependencies. An application function called by a test starts a separate
scope. Pass a named override to substitute a test dependency.

For [SEP-082](082-http.md), a projected handler can accept a normal
`Request` and inject a request-independent connection. Providers receive
only their declared injection edges. They cannot implicitly read the
handler's arguments. An adapter can authenticate the request, handle an
authentication error and pass the user explicitly to the application.
Forwarding request arguments into providers needs a separate design.

HTTP supports response bodies produced after a handler
returns. The call boundary here covers the handler only. A streaming
callback capturing a managed connection must be rejected. Materialize
independent data before returning or manage the connection explicitly
in code that owns the entire send operation. Request-wide scope through
end-of-stream, disconnect and background work requires an additional
protocol with the server. Returning a response does not establish that
it has been sent.

## Implementation notes

1. Parse attributes and managed return annotations. Resolve declarations,
   imports and aliases. Represent the surface callable, private body and
   typed graph separately. Preserve source locations for every edge.
2. Validate targets, graph cycles, signatures, error conversions, effects
   and non-escape constraints before specialization. Export enough summary
   information to type-check a downstream call without exposing private
   providers as callable symbols. Include summaries in cache invalidation.
3. Lower synchronous plans to explicit acquisition, initialized slots,
   a completion stack and one unwind path. Retain setup locals used after
   handoff. Share code with ordinary Result conversions. Ensure early
   returns, test failures and partial setup enter the correct unwind path.
4. Bind test entry points to freshly allocated plans. Record recoverable
   failures without relying on a signal or parsing user output.
5. Lower async plans to task-owned frames with a handoff bit per node and
   a release cursor. Exercise the state machine under controlled races.
   Keep async release unavailable until cancellation barriers are verified.
6. Update the formatter, editor, guide, examples and both compiler paths.
   Provide a diagnostic for any unsupported path. No new native dependency.

## Performance and memory

For V reachable declarations and E dependency edges, traverse each once
per scope in O(V + E) time excluding provider work. Store O(V) readiness
and release state plus retained payloads and live locals. A skipped edge
must not acquire or retain a provider solely reachable through it.
Use precomputed node indices. Avoid per-lookup strings and a global registry.

Compare hand-written scopes and injection on chains and diamonds with
1, 8 and 64 nodes in normal and optimized builds. Record compiler version,
CPU, peak RSS, allocations, binary size, median and spread over ten runs.
Use counters to confirm one invocation per node and zero acquisitions
on fully overridden calls. Check that the ordinary program path links no
injection runtime when unused. No performance results are claimed here.

## Alternatives considered

- A global registry permits dynamic overrides but makes parallel tests
  interfere and hides the dependency graph from static checks.
- Inferring management from any `yield` returning `T` changes diagnostics
  for existing generator mistakes. The explicit return marker preserves
  [SEP-041](041-generators-and-yield.md) and its E0328 effect restriction.
- Separate framework and test fixture markers would duplicate the same
  acquisition, failure and release rules. Ordinary providers already cover
  values that do not need cleanup.

## Design decisions

| Question | Decision | Trade-off |
| --- | --- | --- |
| Can a named override replace a shared node transitively? | Replace the single edge only. | No ambient state, but callers must replace each desired root. |
| How should two failures reach a caller? | Return the primary and report secondary errors separately. | Simpler signatures, limited programmatic recovery. |
| Can callers invoke managed providers directly? | Reject direct calls and reserve explicit scopes for follow-up work. | Avoid an untyped lifetime at the cost of fewer manual composition options. |
| Can a framework prolong the scope? | Restrict it to one call now. | Streaming and background ownership need a future protocol. |

## Validation

- Run all complete examples with and without optimization. Use event logs
  as the oracle for acquisition, body, publication and reverse release.
- Exercise diamonds, import aliases, private dependencies, provider cycles,
  nested calls, explicit overrides, defaults and projected callable values.
  Check that a provider unused by the selected graph never executes.
  Reject defaults capturing injected slots. Compare imported providers
  returning tasks with async declarations of the same callable type.
  Exercise a derived view as a direct call, a callable and a managed edge.
- Fail at each acquisition, body and release position. Check that no
  unacquired node releases, and no later failure replaces a primary error.
  Test mixed error sets with overlapping and incompatible members.
- Reject leaks through nested records, errors, collection mutations,
  returning callbacks, conversions to protocols, delayed tasks and worker
  messages. Accept detached copies. Test use after move and double finish.
- Cancel before start, before and after each yield, during the body,
  during each release and while another task awaits the owner. Verify a
  single release per completed handoff and no post-release reads.
  Race a ready acquisition with cancellation, test initialization failure
  and reject a second suspension with an unregistered obligation. Contrast
  a pending cancellation during synchronous unwind with delivery during
  async release after a body error. Cancel an enclosing task group and
  confirm release starts even when the group refuses new application work.
- Test blocking calls in both phases, hidden effects, handler resumption,
  cold tasks, executor shutdown and forced termination. Exercise ASan and
  leak checks, including failed setup and repeated scoped test runs.
- Verify that ordinary generators, shadowed decorators, functions named
  `inject` and user-defined types named `Resource` retain their behavior.

## Not included

Global singletons, ambient lookup, implicit parameter injection, constructor
or method injection, generic providers, explicit `with` blocks, effectful
iterators, automatic transaction commit or rollback, and request-wide
lifetime extension are outside this proposal. The `@contextmanager`,
`@fixture` and `@usefixture` attributes are unnecessary.

## Delivery and references

Before shipping, validate the public signature, escape checks, secondary
failure policy and cancellation model with a prototype.
Record delivered subsets separately. Integrate the test target through
SEP-122 after the shared semantics exist. Keep [SEP-024](024-regions.md)
independent. No general change to [SEP-028](028-iterator-values-and-consumption.md)
or to user-written [SEP-047](047-design-by-contract.md) contracts is required.

## Revision history

### Update — 2026-12-29

- Accepted the shared injection and resource lifetime design on 2026-12-29.
  Existing generators keep their behavior. Prototype validation and delivery
  remain open in [#770](https://git.rdenadai.dev/rdenadai/sigil/issues/770).

### Update — 2026-12-31

- The native compiler implements injection: synchronous and asynchronous
  scopes, providers across modules, loan checks, secondary failures and the
  cancellation barrier. Status changed from `accepted` to `partial`. The
  Python reference compiler does not accept these programs.
- Added the diagnostic codes `E0439` to `E0441`.
- Open: tests as targets (SEP-122). Tracked in
  [#770](https://git.rdenadai.dev/rdenadai/sigil/issues/770).
- A cancel that races an acquisition now hands its value to the scope, setup
  and body errors that a cancel replaces are reported as secondary, and an
  imported function with parameter defaults can be overridden. The cases that
  the language or the loan check refuse are in the
  [implementation notes](../development/sep-123-implementation.md).
- `@inject` goes before a `test` declaration and the native runner builds a
  graph for each run, replay and shrink attempt, with provider failures and
  failed assertions reported apart from standard error. Status changed from
  `partial` to `implemented`. After a failed assertion the Tasks of the test
  are not resumed; they are not joined either. SEP-122 supplies `conftest.sl`
  lookup, `@parametrize`, `@given` and `@case`: until then a provider that is
  only in `conftest.sl` is unknown, and these attributes on a test are errors.
- Fixed what a review found before delivery. A borrowed resource is no longer
  accepted as an argument of a method or at the wrong parameter of a pipe, a
  local name of one function no longer hides a module value from the handoff
  of another, and a method named like an injected function is not rewritten.
  In a provider whose release awaits, every first `await` of the setup now
  counts as an acquisition, also one that assigns or discards its value, so
  some setups that were accepted must be split. A Task spawned by a release
  runs.
