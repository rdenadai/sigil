---
sep: 129
status: proposed
proposed: 2027-01-02
approved:
implemented:
superseded-by:
categories: [testing, verification]
depends-on: [046, 049, 122]
related: [047, 054, 055, 093]
---

# Finite-State Model Checking

> **Status:** proposed. Design only.

## Motivation

A lock may pass every single-operation test yet fail after two requests
observe the same free slot. SEP-055 can prove local contracts and SEP-054
can shrink generated inputs. A small finite state machine also lets us
enumerate reachable histories and return a shortest failing sequence.
Expose this as an ordinary library usable from tests and command-line tools.

## Proposed interfaces

Propose `std.testing.model`. The following signatures are design notation.

- `explore[S, A](initial: S, actions: list[A], step: Callable[S, A, Option[S]] & {}, invariant: Callable[S, bool] & {}, limits: Limits = Limits {}) -> Report[S, A]`.
  `None` disables an action. A value including an unchanged state is an
  enabled transition. Callbacks are total, deterministic and pure.
- `Limits` has `max_states: int64 = 100000`, `max_edges: int64 = 1000000`,
  `max_depth: int64 = 100` and `check_deadlocks: bool = false`. Count
  distinct states, enabled edges and actions from the initial state.
- `Report[S, A]` owns `verdict: Verdict`, `states: int64`, `edges: int64`,
  `trace: list[A]`, `last: S` and `reason: Option[Reason]`. `last` is the
  witness state on a violation or the initial state otherwise. `Reason` has
  `Invariant`, `Deadlock`, `States`, `Edges`, `Depth` and `InvalidLimits`. `Verdict` has
  `Proved`, `Violated` and `Inconclusive`. Only `Proved` passes a proof test.
- `replay[S, A](initial: S, trace: list[A], step: Callable[S, A, Option[S]] & {}) -> Option[S]`
  returns the final state or `None` at the first disabled action.

Accept immutable value snapshots of booleans, integers, strings, enums,
tuples and records composed of those types. Use exact structural equality.
Reject floats, mutable references, resource handles and custom equality in
v1. No bound of the language states this, so the compiler checks `S` and `A`
at each specialization of `explore` and `replay` and reports the field that
is not admissible, as it does for derivation eligibility. Copy action order
at entry. No I/O, external solver or grammar change.

## Complete examples

Proposed complete test. A turnstile may admit at most one visitor. Action
`1` admits a visitor and `0` resets the count.

```sigil
import std.testing.model as model

fn enter(count: int32, action: int32) -> Option[int32] & {}:
    if action == 0:
        return 0
    return count + 1

fn safe(count: int32) -> bool & {}:
    return count <= 1

test 'admission counterexample':
    let actions: list[int32] = [0, 1]
    let result = model.explore(int32(0), actions, enter, safe)
    assert result.verdict == model.Verdict.Violated
    assert result.trace == [1, 1]
    assert result.last == 2
    assert model.replay(int32(0), result.trace, enter) == 2
```

Insert `if count == 1:` with an indented `return None` before the increment.
The corrected model has two reachable states and a `Proved` verdict.
With `max_states=1` it returns `Inconclusive`. Treat an assertion expecting
`Proved` in either the broken or truncated model as a test failure.

## Semantics

Use breadth-first search. Check the initial invariant even at depth zero.
Process actions in supplied order and check each new state before enqueueing
it. Record a parent and action index for the first discovery. Resolve hash
collisions by comparing complete values. The first violation has minimum
action count with deterministic ties. A failed initial invariant has an
empty trace. A state with no enabled actions is a violation only when
deadlock checking is enabled. A self-loop is enabled.

Examine outgoing edges at the depth boundary to distinguish cycles back
into the visited set from unexplored states. Stop at the first edge that
would exceed a budget, before storing it. Already visited successors do
not consume state budget. Count duplicate enabled actions separately.
Return `Proved` only after the queue drains with complete exploration.
The claim concerns precisely the supplied model, initial state, actions
and invariant. A disconnected implementation gains no guarantee.

On cancellation discard the queue and propagate cancellation. Optimization
must preserve callback order, counters and the witness.

## Error handling

Use `Invariant` or `Deadlock` for a violation, `States`, `Edges` or `Depth`
for truncation and `None` for proof. Nonpositive state budget, negative
depth or negative edge budget returns `Inconclusive` with `InvalidLimits`
and zero work. Callback traps remain ordinary failures.
An impure callback is rejected at its argument by the ordinary purity
diagnostic, E0393 (SEP-046).

Never convert a panic or exhausted search into success.

## Implementation notes

Implement in Sigil using an indexed queue, visited map and parent array.
Records, tuples and enums have no structural hash. Reuse the typed encoding
that the compiler builds for test rows, today internal, as the key of a
state, and measure its cost against the benchmarks below. Keep the runtime
free of model state. Provide an adapter for the existing assertion renderer
that shows the reason and ordered trace. No new native dependency.

## Performance and memory

For V states and A actions with bounded value sizes, expected time O(V*A)
and space O(V + A) plus the returned trace. Include value sizes when hashing
large records. Compare with a reference enumerator on rings, grids and
two-client locks under `tests/benchmarks/model/`. Require one queue entry
per distinct state and no history copy per edge. Measure 20 runs on 1k,
10k and 100k states, normal and optimized, reporting versions, OS, CPU,
median, p95, peak RSS and bytes per state. Target linear retained storage.

## Alternatives considered

Random walks cover larger systems cheaply but cannot certify closure.
Depth-first traversal can use less frontier space and lose shortest traces.
A solver encoding adds a translation layer for ordinary transitions.

## Decisions for review

No open question. Approval of the proposal is the remaining decision.

## Validation

Compare every directed graph up to three nodes with an independent
transitive-closure oracle. Enumerate short paths to check witness length.
Replay every violation. Include no actions, disabled edges, cycles, ties,
collisions, a failed initial state, exhausted limits and exact budget
boundaries. Mutate a guarded transition and require the test to catch it.
Check deterministic traces on each native platform in both build modes.

## Not included

No unbounded proof, liveness or fairness logic, automatic extraction of
program states, scheduler interception or linearizability checker.

## Delivery and references

Start with exploration and replay together, then assertion presentation.
See [property tests](054-property-based-testing.md) and [static verification](055-static-verification.md).

## Revision history

### Update — 2027-01-02

Review before approval. `reason` is now an enum. Said how state types are checked and how states are hashed. The interfaces and the example passed `sigil check` against stub bodies, and an impure callback is rejected by the ordinary purity diagnostic. Kept the design references on Sigil specifications. Compatibility: none, the proposal is not implemented.
