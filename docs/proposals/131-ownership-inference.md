---
sep: 131
status: proposed
proposed: 2027-01-02
approved:
implemented:
superseded-by:
categories: [memory, toolchain]
depends-on: [025, 099]
related: [024, 038, 045, 053, 092, 123, 124]
---

# Ownership Inference and Allocation Elimination

> **Status:** proposed. Design only.

## Motivation

A function that reads a list length should not have to hold a second
owning reference when its caller already keeps the list alive. A local
temporary may fit on the stack. Make these choices automatically where
the compiler can establish lifetime and alias facts. Users keep today's
assignment, identity, mutation, linearity and cleanup rules.

## Proposed interfaces

No new syntax, ownership annotations, type inference rules or public
runtime APIs. Existing `linear` and `affine` obligations are checked before
optimization. The proposal affects native optimized builds only.

- `sigil build PATH --optimize` enables proven transformations once the
  differential and memory gates below pass.
- `--ownership-report` with `--optimize` emits one stable stderr line per
  candidate in source order. Include file, line, column, function,
  decision (`borrow`, `transfer`, `cancel-pair`, `stack` or `keep`) and
  reason. Reasons include `live-owner`, `last-use`, `balanced`, `local`,
  `alias`, `escape`, `weak`, `suspend`, `cleanup`, `size` and `unknown`.
  Counts describe compile-time decisions, never measured runtime savings.
- `--no-ownership-opt` with `--optimize` disables this pass alone for
  comparison. Allow the report to show `keep disabled` in this mode.
  Include the pass version and effective setting in object cache keys.

Neither switch changes program output within the stack limits below. No
field is consumed at the language level. No new effects or runtime traps are
introduced.

## Complete examples

Save as `names.sl`. The program works without the proposed options.

```sigil
fn count(names: list[string]) -> int64:
    return names.len()

fn main() -> None:
    let names: list[string] = ['Ada']
    let alias = names
    print(count(names))
    alias.append('Lin')
    print(count(names))
```

```sh
sigil build names.sl --optimize --ownership-report
./build/names
sigil build names.sl --optimize --no-ownership-opt
./build/names
```

Both runs print `1` then `2`. A borrowed argument can be valid during
`count`. Treating `names` as uniquely owned across the append could break
the second observation. Replacing the last print with `print(names.get(2))`
must still produce the same bounds failure at the same source operation.

## Semantics

Track storage identities, aliases and ownership obligations per control
flow edge after specialization. A reference carries either an obligation
to release one strong count or a borrow backed by a live owner. A join
requires agreement on every incoming edge or conservative normalization.

1. Summarize each parameter as read-only, mutated, captured, returned,
   consumed or unknown. Combine possible targets conservatively. Iterate
   recursive groups to a fixed point or use unknown summaries.
2. Borrow only if a strong owner dominates the use and remains alive on
   every path through it. Reject a possible reentrant mutation that can
   invalidate that owner, including replacement of a container element.
3. Transfer an existing obligation at its last use if the source has no
   remaining normal or exceptional use. Suppress exactly its old release.
   A last use alone never proves uniqueness.
4. Remove a balanced retain/release pair only when no intervening event
   observes counts, weak liveness, destruction, uniqueness or mutation
   behavior. Preserve destructor order on return, `try`, unwind and cancel.
5. Stack-promote only fixed-size, nonescaping compiler-private storage
   with known alignment, no identity exposure, no finalizer and no path
   to heap-only runtime operations. Limit additional stack to 4096 bytes
   per frame, exclude recursive frames and reuse loop slots only after
   lifetime end. Keep heap-backed collection contents on the heap. Promote
   nothing in code that runs on Task or worker stacks until their frame
   growth is measured, since deeper frames lower the recursion and call
   depth that a program reaches.

Treat unknown FFI, closure capture, task handoff, continuation suspension,
weak references and managed cleanup as barriers unless independently
proved safe. Preserve C ABI and leave public entry points ownership-compatible.
Never grant in-place mutation solely from a reference count reduced by
the pass. Preserve persistent collection snapshots and reference identity.

## Error handling

A missing proof keeps existing lowering. Reject an invalid transformation
internally before emitting the affected function and fall back to its
original ownership plan. A failed internal verifier is a compiler bug
in development builds. CLI misuse exits 2 before emission, for example:

```text
--ownership-report requires --optimize
```

Source errors such as use after finishing a linear resource keep their
original diagnostic and span even in dead code.

## Implementation notes

Tests run unoptimized, so a defect of this pass would not show in them. The
native suite with `--optimize` and AddressSanitizer runs in the full CI run,
started by hand before a release, and must pass before the pass is on by
default in optimized builds.

The allocation work of issues 805 and 806 overlaps. Measure the baseline
after it, so that a gain is not counted twice.

Build the ownership plan in Sigil between typed control flow and LLVM
emission. Audit existing cleanup in `codegen_scalars` and C runtime
operations before assigning summaries. Use a verifier to balance obligations
at exits, validate borrow lifetimes and check stack pointers cannot escape.
Start with reports and pair cancellation. Add transfers, borrows and stack
storage separately behind the comparison switch. No new native library.

## Performance and memory

With B blocks, E edges and L tracked values, bitsets require O(B*L) bits
per fact family and O(E*L) bit work per dataflow pass. Bound analysis to
64 passes per recursive component, then retain conservative lowering.
Measure lists, strings, nested records, weak aliases, persistent snapshots
and async captures under `tests/benchmarks/ownership/`. Compare normal,
optimized and pass-disabled builds over 20 paired runs. Record OS, CPU,
compiler, LLVM, allocation and retain counts, compile time, median, p95
and peak RSS. Target removal of a known redundant pair in a fixture and
no more than 5% median compile overhead. No speedup assumed.

## Alternatives considered

Explicit moves put compiler details into ordinary application code.
LLVM alone lacks Sigil cleanup and custom runtime ownership contracts.
Keep region semantics separate until independently approved.

## Decisions

- Up to 5% median compile overhead and one more full CI run with `--optimize` before a release are accepted.

## Decisions for review

| Question | Recommendation and trade-off | Decision or evidence still needed |
| --- | --- | --- |
| When? | Keep proposed until after v1.0.0: it is an optimization with a risk of memory defects, and the baseline work comes first. | Choose before or after v1.0.0. |

## Validation

Include names bound by destructuring a temporary value, the shape of a
former use after free (issue 888). Compare output, exit, diagnostic spans, release traces and peak live
objects with the pass disabled. Require sanitizer-clean execution and
balanced obligations on each native target. Exercise duplicate aliases,
nested fields, borrowed elements during resize, unknown calls, closure
escape, weak upgrade, task cancellation, `finally`, tail calls and
allocation loops. Inspect generated IR and instrument runtime counters
to distinguish a real removal from a misleading report.

## Not included

No new borrow checker surface, changes to runtime representation, inferred
linearity errors, region syntax or removal of reference counting globally.

## Delivery and references

Deliver observability, local transformations and escape analysis separately.
See [linear values](025-linear-types.md), [weak references](092-weak-references.md) and
[resources](123-dependency-injection-and-managed-resources.md).

## Revision history

### Update — 2027-01-02

Review before approval. Bounded stack promotion on Task and worker stacks, required an optimized sanitizer run in CI, set the baseline after issues 805 and 806 and added a validation case for a borrowed value. Kept the design references on Sigil specifications. Compatibility: none, the proposal is not implemented.

Recorded the answers of the review under Decisions. The status stays proposed.
