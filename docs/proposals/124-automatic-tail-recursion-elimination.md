---
sep: 124
status: implemented
proposed: 2026-12-29
approved: 2026-12-29
implemented: 2026-12-29
superseded-by:
categories: [fundamentals, memory, toolchain]
depends-on: [006, 007, 036, 047, 055]
related: [011, 014, 018, 021, 022, 023, 025, 034, 041, 046, 048, 051, 092, 122, 123]
---

# Automatic Tail Recursion Elimination

> **Status:** implemented for direct scalar tail calls, including recursive
> contract checks. See [eligibility](#which-calls-are-guaranteed) for the
> scope of the stack guarantee.

**Guide:** [Functions](../lang/01-basics/07-functions.md#tail-recursion), [Linting](../lang/tools/linting.md). **Example:** [30d-tail-recursion.sl](../examples/04-expert/30d-tail-recursion.sl).

[Issue #777](https://git.rdenadai.dev/rdenadai/sigil/issues/777)

## Motivation

A state machine written as a function can return the next state by calling
itself. If the caller has nothing left to do, one activation can implement
all of those steps. Before this change a program could exhaust its stack in a normal build
and run indefinitely with `--optimize`. Increasing the stack postpones the
failure. Requiring an attribute would make the result depend on an opt-in.

Guarantee bounded stack use for a specified set of direct self calls in
every build. Keep the ordinary call semantics for arguments, checks and
observable effects. Warn separately about functions with no apparent way
to return without calling themselves.

## Proposed interfaces

No keyword, attribute, module, flag, ABI change or grammar change. Use
the existing [function](007-functions.md) and [control flow](006-control-flow.md)
syntax. The compiler must eliminate every eligible edge before optional
optimization. No `@tailrec` annotation is required or introduced.

An **edge** here is one call site in a particular function. A **step** is
one successful transfer along an eligible edge. For a fixed compiled
function, any number of consecutive steps uses a bounded amount of
additional native stack, independent of the number of steps. Include all
compiler-generated wrappers and temporary storage in this bound. Never
replace the call stack with an unbounded list of pending returns on the heap.

Each step may run other code. That code can have its own stack and heap
requirements. Only work that completes before the next step can be
charged separately. An ordinary call that stays active through the next
step breaks the chain. See [Performance and memory](#performance-and-memory).

This is a space guarantee. A function can still fail, block or run forever.
[Termination](055-static-verification.md#termination) remains a separate
question. The optional lint is described under [Diagnostics](#diagnostics).

## Complete examples

### Two inputs change at once

```sigil
pure fn gcd(a: int64, b: int64) -> int64:
    requires a >= 0 and b >= 0
    decreases b
    return b == 0 ? a : gcd(b, a % b)

fn main() -> None:
    print(gcd(1071, 462))
    print(gcd(17, 0))
```

Prints `21` then `17`. Only the selected arm executes. Both arguments
read the previous values. Storing the new `a` first would incorrectly
compute `b % b`. Every recursive step checks its own contract.

### A deep finite computation

```sigil
fn total(n: int64, acc: int64 = 0) -> int64:
    requires 0 <= n <= 10000000
    decreases n
    if n == 0:
        return acc
    return total(n - 1, acc + n)

fn main() -> None:
    print(total(0))
    print(total(10000000))
```

Expected output after implementation:

```text
0
50000005000000
```

The default applies only to the two outer calls. The recursive edge
passes both arguments. Compare the second result to the independent
formula `n * (n + 1) // 2` in this input range. The small result alone
does not establish a bound on stack use.

### A traversal with a default and named arguments

```sigil
fn mark(value: int32) -> int32:
    print(value)
    return value

fn step(n: int32, a: int32, b: int32, extra: int32 = 10 * a + b) -> int32:
    if n == 0:
        return extra
    return step(n - 1, b=mark(a), a=mark(b))

fn main() -> None:
    print(step(1, 3, 8, 100))
```

Prints `3`, `8`, `83` on separate lines. The two calls to `mark` run in
written order. The omitted `extra` reads the newly bound parameters.
Reading the old pair would produce `38`.
Reusing the outer default or evaluating either argument twice changes
the trace.

### A failed measure

```sigil
fn stuck(n: int32) -> int32:
    requires n >= 0
    decreases n
    if n == 0:
        return 0
    return stuck(n)

fn main() -> None:
    print(stuck(2))
```

With runtime checks the first recursive transfer fails. There is no
printed result. The report includes the clause and recursive call site:

```text
contract violated: decreases n: the value did not get smaller
```

The base case is reachable for some inputs. The proposed unconditional
recursion warning does not diagnose this example. The existing verifier
can report an unproved decrease under `--verify`.

### An intentional infinite computation

```sigil
fn forever() -> None:
    print('tick')
    forever()

fn main() -> None:
    forever()
```

With a functioning output stream this keeps printing `tick` until stopped.
Both build modes must use bounded stack for the recursive edge. Run this
example under an external time limit with bounded output collection.
A timer in the same cooperative executor cannot interrupt arbitrary
synchronous work. Prefer a source loop when infinite repetition is intended.

## Semantics

### Which calls are guaranteed

Use the resolved source program before inlining, proof-based check removal,
constant folding or other optional optimizations. The following rules are
the minimum required in version one. A successful native build must honor
them. More optimization is allowed when it preserves the same semantics.

1. The caller is an ordinary synchronous, non-generic module function with
   a Sigil body. The callee is that same declaration, reached directly by
   name with the same signature. Ordinary `export`, `pure` and verifier
   directives are allowed. Exclude `main`, local functions, lambdas, methods,
   decorators, externally supplied bodies, C exports, reloadable functions,
   variadics, generators, async bodies and injected functions.
2. Each parameter and the return type is a simple scalar, with `None`
   also allowed for the return. Simple scalars are `bool`, `byte`, `char`,
   `int8`, `int32`, `int64`, `float32` and `float64` after resolving aliases.
   Exclude refinement types, user-defined conversions and overloads that
   would run after the recursive call. Preserve ordinary checks and
   conversions of the inputs.
3. The declaration has no `ensures`, user-defined effect signature or
   resumable handler. Entry preconditions and a direct `decreases` are
   allowed. Ordinary console output, mutation and synchronous blocking
   elsewhere in the body retain their normal effect checks and order.
4. The call is in a tail position defined below. It passes ordinary
   positional or named arguments, optionally with defaults. Spreads,
   partial applications, pipes, implicit protocol dispatch and calls
   through a stored function are outside the guarantee.
5. No work in the caller remains after the call. Apply the source lifetime
   rules below even if an optimization could prove some work redundant.

Use declaration identity, never a matching identifier string. Explicit
recursion in a function imported from another module is handled where its
body is compiled. Invoking that function through a callable does not
invalidate the direct calls inside its body. A new dynamic call through
that callable still starts an ordinary activation.

### Tail positions

- The entire expression of `return f(...)` is in tail position. Parentheses
  do not change it. For a conditional expression in tail position, each
  result arm inherits that position. Its condition does not.
- In a `None` function a standalone self call qualifies if its only normal
  continuation through the enclosing blocks is immediate function exit,
  a bare `return` or `return None`. Include an implicit fallthrough at the
  end of the function. A loop back edge is a continuation.
- A return inside `if`, a statement `match` arm or a source loop may
  qualify when it exits the whole function and meets the lifetime rules.
  A nested recursive call used to evaluate an argument is an ordinary
  call. Only the outer call in `return f(f(n))` can be a step.
- No other expression propagates tail position in the initial guarantee.
  In particular, arithmetic, short-circuit operators, `try`, result
  wrapping, casts, a match scrutinee and binding a result to a local
  before returning it do not qualify. Do not perform reassociation,
  synthesize an accumulator or change numeric evaluation order here.

| Source shape inside `f` | Required treatment |
| --- | --- |
| `return f(b, a % b)` | Step if the other conditions hold |
| `return done ? value : f(next)` | Step on the false arm only |
| `return 1 + f(n - 1)` | No guarantee, addition is pending |
| `return f(n - 1) + f(n - 2)` | Neither call qualifies |
| `return other(n)` where `other` calls `f` | Mutual recursion is deferred |
| `return alias(n)` where `alias` holds `f` | Indirect call is deferred |
| `f(n)` followed by `print(n)` | Output remains pending |
| `return f(n)` inside a protected `try` | The active handler excludes it |

Classify each edge independently. A function with a non-tail branch can
still have an arbitrarily long chain of eligible calls on another branch.
A bound for the entire computation additionally requires bounding all
other calls, including callbacks, argument evaluation and contract helpers.

### Lifetimes and pending work

For the mandatory subset, inspect the source scopes that would remain
active at the ordinary call, including implicit temporaries. No eligible
edge may keep any of the following alive across the call:

- A local, argument temporary, pattern binding or loop cursor requiring
  destruction, reference counting, finalization or dynamic storage.
  Include a value retained by a hidden owner even after its last read.
- A reference to caller storage, an escaped or captured local, a live
  borrow, a pending linear or affine obligation, or a pointer into a frame
  in unsafe code. Exclude calls inside unsafe blocks.
- An active exception or effect handler, a `finally` block, pending
  cleanup, a return in progress, a suspended continuation, a task frame
  or an outstanding [SEP-123](123-dependency-injection-and-managed-resources.md)
  acquisition or release.

A completed statement that printed a literal does not disqualify the
following call. A managed local whose ordinary scope still owns it does.
Use lexical destruction boundaries for this distinction. If a block ends
before the call, run all its normal cleanup first. Observability includes
weak references under [SEP-092](092-weak-references.md), traps and
destructor effects. Never move a release from after the child returns to
before it starts merely because the parent never reads the value again.

For example, a function returning the recursive result may hold the only
strong reference to an object observed by the child. Dropping that
reference to reuse the caller changes what the child can see. An
injected function likewise opens a new scope for an explicit recursive
call. Reusing a cached provider across steps would change its behavior.

For additional, optional optimizations require proof of equivalent
lifetimes on every path, including failed argument evaluation and
cancellation. When such proof is missing outside the mandatory subset,
keep ordinary lowering. Never silently lose the mandatory guarantee.

### Argument binding and transfer

Use two logical parameter sets. The following order specifies observable
behavior, without requiring a particular representation.

1. Start from the current activation. Preserve its entry measure even
   when a parameter or another local has changed since entry.
2. Evaluate supplied arguments once in written order, retaining all
   values required by the ordinary call. Bind by the existing parameter
   map. Preserve side effects between expressions, including writes to
   shared objects. This is parallel parameter replacement, not a snapshot
   of global state.
3. Evaluate omitted defaults in declaration order using the declaration's
   lexical environment and the already bound **next** parameters under
   [SEP-007](007-functions.md). Preserve the normal conversion, check and
   temporary ownership rules. Do not re-evaluate an explicit argument.
4. If evaluation fails, diverges or exits early, follow the original
   path. Do not install any new parameter or enter the next invocation.
   Finish only the cleanup due at that point.
5. Transfer the fully prepared values together, along with the incoming
   source location and previous measure when required. End the old
   logical activation without running any code after the child. Branch
   to the logical function entry checks. Reinitialize all body locals
   when their declarations execute again.
6. A base return follows the normal return path once. The original
   external caller receives exactly that result. There is no delayed
   cascade of returns for the eliminated edges.

### Contracts and verification

The transition must be equivalent to entering the same ordinary function
through the same recursive call site. Preserve [SEP-047](047-design-by-contract.md)
and [SEP-055](055-static-verification.md), including these requirements:

- The initial entry has no previous measure. Recursive entries run
  `requires` on the new arguments and compare the new measure with the
  caller's saved entry measure. Retain the nonnegative check. Preserve
  the order, count, conversion and failure priority of ordinary contract
  checks. In particular, the implementation can evaluate a measure for
  the comparison and again when recording the next entry value.
- A fresh physical frame does not reset an existing measure. A non-tail
  recursive call or a call to another member of the same measured
  recursion still passes its caller's saved measure and location.
  For example, after a step from `f(2)` to `f(1)`, a non-tail
  `return 1 + f(1)` must fail `decreases n` at that second call.
- Keep clause location, recursive caller location and blame. On a transfer
  through a different branch, update the location to that call site.
  Nested helper calls must not overwrite the outer call's diagnostic state.
- Keep the source call graph for verification. `@verify(strict)` and
  `--verify` see the same proof obligations as before. The existing
  proof-based removal mode alone can omit a proven check. Elimination
  does not itself establish termination or purity. Preserve the verifier's
  per-call destination. A proven call can bypass `$contract$again`
  and enter `$contract$kept` without the previous measure. It still
  records the new measure. Unproven sibling edges keep their checks.
- An `ensures` clause can refer to a different argument on every return.
  Evaluating only the outermost or innermost postcondition changes
  behavior. Exclude the whole declaration even if a particular build
  removes every check. Do not save one postcondition environment per step.

### Concurrency and other contexts

A synchronous eligible function called by a task, worker or generator
gets the same guarantee within its current stack. Do not introduce an
implicit yield, await, cancellation point, deadline or fairness guarantee.
Async self calls and cancellation across suspended frames remain governed
by [SEP-023](023-async-await.md). Multi-shot effects require preserving
captured continuations under [SEP-022](022-effects.md).

Use the same rule when emitting eligible Sigil bodies for compile-time
evaluation under [SEP-051](051-compile-time-execution.md). Preserve the
evaluator's time, memory and isolation limits. Replacing stack exhaustion
with a timeout can change the reported resource failure. The source
termination rules still apply to proofs. Count a logical body entry once,
using the existing step charge on the back edge. Do not charge another
synthetic entry. Real check helpers retain their own charges. Under the
10,000,000-step limit for constant refinement predicates, a newly completed
evaluation can now remove a true check or diagnose a false one with
`E0401`. An unavailable evaluation leaves the runtime check in place,
including under `--check`.

## Error handling

Ordinary type errors, overflow rules, failed contracts, ownership errors
and uncaught failures keep their existing behavior. No new `Result` type
or catchable stack error is introduced. A mandatory edge the backend
cannot implement is a compiler defect. Stop that build with an internal
diagnostic at the call site and do not publish a nonconforming artifact.
An ineligible call remains legal without a warning about optimization.

The intended compatibility change is the removal of stack exhaustion
caused solely by eligible steps. Very deep finite calls may now return.
An unbounded chain may now continue until externally stopped. Other
recursive code can still exhaust the stack. Native backtraces may show
one physical frame for many logical invocations. Preserve source spans
for errors and coverage without storing an unbounded history.

### Diagnostics

Register `unconditional-recursion` (`L0503`, default `warn`, no automatic fix)
to [SEP-036](036-linter.md). Use `sigil lint`, its per-line suppression,
configuration, exit codes and JSON envelope. Keep `sigil check` and
ordinary builds free of a new mandatory diagnostic. The lint registry owns the code.

For the `forever` example in a file named `forever.sl`:

```text
warning[L0503]: 'forever' has no return path without a direct recursive call
  --> forever.sl:3:5
```

This is a structural warning about control flow, independent of whether
the call is in tail position. It makes no claim about exceptions, failed
checks, available memory or termination of a helper. Also warn on
`return 1 + f(n)` when the same criterion holds. Do not infer recursion
from a name shadowed by a parameter.

Use the following conservative analysis on resolved source functions:

1. Build the intraprocedural control flow graph of a synchronous module
   function. Exclude async functions and generators. Calling a generator
   constructs a cold cursor and does not execute its body. Skip dynamic
   dispatch as evidence of a direct self call. Include conditional arms, short circuits, match fallthrough,
   early propagation and implicit returns. Treat every ordinary value
   condition as unknown. Do not use optimizer reachability. Skip functions
   with dynamic control transfers the graph cannot model.
2. Starting at entry, stop each path at the first direct self call,
   after walking its argument evaluations. Do not descend into nested
   functions or implicit contract helpers. A reachable return, fallthrough
   or propagation without such a call suppresses the warning.
3. Suppress the warning on a reachable cycle before the first self call,
   an explicit terminal operation such as `process.exit`, a known
   unconditional trap or an unresolved exit. Ordinary calls, including
   `print`, may return normally. Require at least one reachable self call.
4. Otherwise report one finding per declaration at the earliest first
   self call in file order. Respect a suppression at that location.
   The source ranges and result must be identical across build modes.

Use resolved declarations and source spans in the analyzed tree. The
linter's second parse creates different node objects.
Never report generated contract functions as separate findings.

## Implementation notes

### Source analysis

Resolve the source function and its generated contract entries from
analyzer symbols. Compare the actual direct callee by function identity
in the builder, before serializing IR. The compiler has already evaluated
and bound all arguments and emitted cleanup. Follow only an immediate
return, empty joins and result phis that forward this call. Any remaining
instruction, including a release, prevents that transfer.

The verifier and linter consume the source call graph. Lower the eligible
edges after semantic and ownership checks. A change of compiler version
must invalidate cached artifacts built without the guarantee. Source
edits to defaults, contracts, imports or cleanup must invalidate all
affected decisions through the ordinary dependency graph.

### Native lowering

Use a loop in Sigil's code generator. A possible arrangement is:

```text
physical entry   reserve fixed slots once, receive initial inputs
       |
       v
logical entry    bind inputs, run entry checks, record entry measure
       |
       v
body             execute source statements
       |                                  |
       v                                  v
transfer         evaluate next inputs     base return
                 commit together          ordinary cleanup and return
                 branch to logical entry
```

- Keep the public calling convention, hidden environment, exported
  symbols and function values unchanged. Non-tail calls enter the usual
  function. Do not replace every use of its name with a private entry.
- Use block parameters, phi nodes or fixed stack slots. Branch to a
  dedicated header, never to the LLVM function entry block. Rebuild the
  logical state on each incoming edge. Preserve surrounding compiler
  scope tracking on sibling branches. A transfer from a nested loop
  targets the function header, never the innermost `continue` target.
- Audit every instruction on a cycle. An `alloca` reached on every step
  can still exhaust the stack even if no call instruction remains.
  Reserve reusable storage outside the cycle or restore transient stack
  space on every back edge after all dependent values have been consumed.
  Cover compiler temporaries, binding slots, contract and diagnostic data,
  spills, sanitizer instrumentation and storage in inlined helpers.
- Emit no unbounded chain of retained environments, deferred cleanups,
  argument buffers, diagnostic records or trampoline nodes. Avoid
  introducing assumptions that a silent infinite loop must make progress
  or that a non-returning function eventually returns.
- Apply the same lowering before optional LLVM passes, including in
  test binaries and imported modules. Preserve coverage for the original
  call and chosen arm. A synthetic loop contributes no source branches
  under [SEP-122](122-unified-test-api.md).

### Current compiler integration points

| Component | Work |
| --- | --- |
| [Recursive contracts](../../src/analyzer/contracts/recursion.py) | Retain identity through the measured entry, body and recursive checks |
| [Argument preparation](../../src/codegen/expressions/calls/arguments.py) | Share evaluation order and temporary ownership with ordinary calls |
| [Function and return emission](../../src/codegen/statements/functions.py) | Separate physical setup, logical entry, transfer and true return |
| [Contract emission](../../src/codegen/contracts.py) | Carry the precise caller location and compare the previous measure |
| [Ownership scopes](../../src/codegen/statements/ownership/scopes.py) | Account for active cleanup, temporary storage and transferred values |
| [Lint registry](../../src/linter/rules.py) | Add one configurable safety warning using existing reporting |

In ordinary lowering a measured recursive call traverses generated
`$contract$body`, `$contract$again` and `$contract$kept` functions. Lower
this cycle inside one activation, or use bounded check helpers that
return to it before transfer. A jump that skips the recursive checks is
incorrect. So is recursive re-entry through a wrapper on each step.

No added native library or runtime stack-size setting is needed. Retain
existing [stack overflow reporting](../../src/runtime/stack.c) for calls
that still consume stack. Require equivalent behavior from each compiler
path before it advertises support.

## Performance and memory

For a fixed function making N consecutive steps, the required extra stack
is O(1) in N. The compiler may use O(P) staging space for P parameters
and a fixed amount of local storage per activation. Time is O(N) for
constant-cost steps plus the actual cost of arguments, checks and body
work. This does not constrain the size of a data structure built by the
program or the independent stack usage of an ordinary nested call.

### Before implementation

Observed on Linux x86-64 at `27dcc5ab3`, LLVM 20.1.8, with an 8 MiB main
stack. Each program above was built with `bin/sigilc` and again with
`--optimize`. The binaries ran separately with a two-second deadline.
The infinite example sent stdout to the null device.

| Program | Normal | Optimized |
| --- | --- | --- |
| `gcd` | 21, 17 | 21, 17 |
| `total` | 0, then stack overflow | 0, 50000005000000 |
| `step` | 3, 8, 83 | 3, 8, 83 |
| `stuck` | Failed decrease at the recursive call | Same clause and caller |
| `forever` | Stack overflow | Stopped at the deadline |

The normal IR of `total` contains the wrapper cycle above. The optimized
IR of `forever` contains a loop back edge. These observations establish
the discrepancy in the parent revision.

### Acceptance measurements

Under `tests/benchmarks/`, compare an explicit source loop, the equivalent
eligible function and the previous compiler. Use runtime inputs and an
observable checksum so folding an entire workload cannot pass the test.
Use depths 1, 1,000, 100,000 and 10,000,000, with and without checks.
Verify emitted code before timing. Record target, compiler revisions,
LLVM, flags, stack limits, median and spread over at least ten repetitions,
compile time, executable size, wall time, allocation counts and peak RSS.

Measure stack separately from RSS. Sample a native stack pointer in the
same fixed-size, non-inlined test probe at identical body locations after
warm-up. Compare against its initial value on the same thread or fiber.
Inspect pre-optimization IR and final code for calls and repeated stack
allocation. Verify that the maximum displacement reaches a fixed plateau
as depth grows and no live compiler-owned allocation count scales with
depth. Compare with a deep run under a reduced, documented stack limit
large enough for initialization and one iteration. A passing timing run
alone cannot establish a stack bound. Investigate regressions relative to
the explicit loop before release.
See the [recorded results](../../tests/benchmarks/tail_recursion/README.md#recorded-comparison) for the first Linux x86-64 run.

## Alternatives considered

- Relying exclusively on `--optimize` leaves the space behavior dependent
  on optional passes and inlining of contract wrappers.
- Running a tail-call pass on every build may help more programs. It
  cannot serve as the only enforcement mechanism for the source rules.
- A mandatory tail-call instruction is an alternative for compatible
  calling conventions. It leaves analysis of outstanding work and
  contract wrappers to the frontend and complicates portability.
- An explicit `@tailrec` could request a diagnostic when a future edit
  breaks eligibility. The automatic guarantee needs no annotation. A
  separate assertion of eligibility could be useful later.
- A recursion depth counter can stop valid deep computations and would
  add an unrelated runtime policy. Termination proofs and explicit
  budgets address different problems.

## Design decisions

| Question | Decision | Validation |
| --- | --- | --- |
| How wide should the first guarantee be? | Require the scalar subset, allow proven extensions | Test the boundary against real traversal code and ownership traces |
| Should every postcondition exclude a function? | Yes, keep eligibility stable across proof modes | Test distinct failure sites at inner and outer returns |
| Where should the warning live? | In `sigil lint` with normal suppression | Measure false positives on the standard library and examples |
| Can multiple declarations share a loop? | Defer mutual recursion | Demonstrate compatible lifetime, call-site and measure semantics first |

## Validation

- Exercise all complete examples with normal and optimized native builds.
  Test multiple recursive sites, zero arguments, early exits, conditional
  arms, statement matches, loops, void fallthrough, positional and named
  calls, omitted defaults, permutations and imported functions.
- Compare finite traces against a small ordinary-call reference at safe
  depths. Use a separate iterative oracle at large depths. Randomize
  argument permutations and compare side effects, final results and
  failure locations. Include a failed later argument and unused defaults.
- Exercise `requires`, negative measures, unchanged measures, strict
  verification, removed checks and an entry with no preceding measure.
  Assert recursive caller spans in both branches. Include a shadowed
  function name and separate simultaneous invocations on workers.
- Cover obligation boundaries with pending `ensures`, active `finally`,
  a weak observer, borrowed values, affine moves, closures, FFI, injected
  dependencies when available and suspended handlers. Verify cleanup order,
  observable output and release counts. Use sanitizer and leak checks.
- Inspect IR control flow before optional optimization. Follow calls
  through generated functions and check that consecutive eligible edges
  cannot accumulate frames. A mixed cycle can still grow. For example,
  alternate `return mixed(n - 1)` on even inputs with
  `return 1 + mixed(n - 1)` on odd inputs, returning zero at zero.
  Input 40 gives 20 and needs 20 ordinary recursive returns. Inspect storage on every back edge. Do not rely on
  generated symbol spelling or the total absence of calls in a function.
- Test `L0503` with reachable base cases, nested lambdas, self calls in
  arguments, shadowing, early propagation, short circuits, suppression,
  `deny`, JSON and `--fix`. Ensure the warning never enables elimination.
- Keep [existing overflow tests](../../tests/e2e/test_native_stack_overflow.py)
  for non-tail recursion. Run intentional infinite cases in child processes,
  bound output, enforce a deadline, observe repeated progress for emitting
  cases and reap children even on test failure. Check silent loops too.
- Repeat on supported architectures, in test and application builds,
  under sanitizers, with warm and cold caches and in the compile-time
  evaluator. Confirm that stale artifacts cannot bypass the guarantee.

## Not included

Mutual tail-call elimination, general proper tail calls, arbitrary
indirect recursion, an automatic accumulator transformation, memoization,
a depth limit, `@bounded`, `@tailrec`, and general termination inference
are outside the first guarantee. Existing laws for arithmetic, effects,
postconditions, resource cleanup and cancellation continue to apply.

## Delivery and references

The [lowering pass](../../src/codegen/tail_recursion.py) splits fixed
storage from logical entry. It restores any transient stack allocation on
the back edge. The generated check helpers reuse the analyzed prefixes
of the original wrappers. [L0503](../../src/linter/recursion.py) runs
on analyzed bodies independently of code generation.

Each candidate must belong to an eligible source position and forward
the result unchanged in generated control flow. A protected or unsafe
call does not disable an independent safe return in another branch.
The lint conservatively skips paths with unmodeled control flow, including
guarded matches, loops and early propagation. It never enables a transfer.
The native stack measurements cover Linux x86-64. Recheck the bound on
each additional target before relying on it there.

- [IR and evaluator tests](../../tests/codegen/test_tail_recursion.py)
- [Native tests](../../tests/e2e/test_native_tail_recursion.py)
- [Lint tests](../../tests/linter/test_recursion.py)
- [Benchmark and measurement protocol](../../tests/benchmarks/tail_recursion/README.md)
