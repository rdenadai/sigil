---
sep: 128
status: proposed
proposed: 2027-01-02
approved:
implemented:
superseded-by:
categories: [testing, toolchain]
depends-on: [122, 127]
related: [054, 055, 110, 123]
---

# Dependency-Aware Test Execution

> **Status:** proposed. Design only.

## Motivation

A developer editing a parser needs quick feedback from its consumers.
Filtering by name misses callers. A prior green result is reusable only
when the runner knows every input that could affect that test. Preserve
the full run as the default and show exactly what was omitted.

## Proposed interfaces

Extend `sigil test PATH` in the native runner.

- `--affected` requests local reuse. It enables the execution graph from
  SEP-127 for this invocation. The first run executes every selected case.
- `--explain-selection` requires `--affected`. Print one decision per case
  on stderr in discovery order, with a reason and the dependency path.
- Without `--affected`, execute all cases selected by existing filters.
  No new syntax, attributes, runtime effects or project defaults.

In affected mode add `selection` to the JSON report with integer `selected`,
`executed`, `reused` and `pending` counts and a `decisions` array. Entries
have `id`, `action` (`run`, `reuse`, `pending`), `reason` and `path` (an
array of qualified names). Preserve executed results and exit rules.
Never count a reuse as a new pass or replay captured output.

## Complete examples

Save as `cart_test.sl`. The flags and summaries below are proposed.

```sigil
fn price(n: int32) -> int32:
    return n * 10

fn total(n: int32) -> int32:
    return price(n) + 5

test 'cart':
    assert total(2) == 25

test 'independent':
    assert 4 + 1 == 5
```

```sh
sigil test cart_test.sl --affected
sigil test cart_test.sl --affected --explain-selection
```

Expect two executions, then two reused results with exit 0. Change `10`
to `12`. The next affected run must fail the cart assertion, even though
the public type of `price` stayed the same. The independent case remains
reusable. A subsequent ordinary run executes both and also fails.

## Semantics

Compiling dominates a test run, so reusing execution alone saves little.
Store the discovered cases and rows of each test file, keyed by the digest
of every source they depend on. When all selected cases of a file are
reusable, skip its code generation. Otherwise compile the file, discover
current rows and apply filters before looking up decisions. A file is
skipped only if its sources passed analysis with the same digests, so no
compile error or invalid fixture is hidden. Identify a case by canonical project, package, module, test,
row identity and ordered typed inputs using SEP-122. Skip reuse for
dynamic discovery with incomplete provenance.

Follow execution edges transitively through defaults, protocol dispatch,
closures, instantiated functions, generators, setup and cleanup. Include
runtime, compiler, target, optimization, configuration, verification and
test harness versions. A changed callee body invalidates every reachable
test even when callers still type-check. An added candidate invalidates
the dispatch set. Unknown edges invalidate their possible consumers.

Only reuse proven deterministic, isolated passes. The proof is the purity
analysis of SEP-046, applied to the case body, its setup and its cleanup. A
case that it rejects always runs, which covers output, environment, time,
randomness, snapshots, filesystem, network, processes, FFI and shared
mutable state. Cases that depend on task scheduling also run.
Treat generated trials, shrinking, replay and solver runs as ineligible
initially. Coverage and snapshot refresh force full execution of selected
cases, with a reason. A fixed seed alone gives no exemption.

The key of a stored pass includes the sanitizer, coverage and optimization
modes, so a pass without AddressSanitizer is never reused by a run with it.
Store the last complete successful affected run per selection atomically.
Only publish after teardown and all workers succeed. Invalidate the
selection on interruption or failure. A run with no selected tests retains
the existing empty-selection behavior. An entirely reused nonempty run
succeeds and prints the reuse count. Fail-fast leaves unstarted work pending.

## Error handling

Unreadable history, schema mismatch or an incomplete graph means execute.
Use stable reasons `new`, `changed`, `unknown`, `external`, `full-mode`,
`unchanged` and `stopped`. Invalid option combinations fail before discovery
with exit 2 and a diagnostic at the option:

```text
--explain-selection requires --affected
```

Keep the same assertion spans and failure output as an ordinary run.

## Implementation notes

Implement selection between discovery and job dispatch in `driver/testing`.
Read execution edges from the analyzer. Keep history separate from
property replay data and persist no raw inputs or application output.
Use private local storage and atomic replacement under a per-selection
lock. Contending runs may execute fully without publishing. No new library.

## Performance and memory

Compute a reverse closure once in O(V + E) graph time and space plus O(T)
case decisions. Recover explanation paths lazily. Under
`tests/benchmarks/affected/` measure 10,000 cases with 0%, 1%, 50% and
100% affected against ordinary runs. Target at least 2x faster median for
1% affected and under 15% overhead when everything runs. Record native
compiler, LLVM, OS, CPU, jobs, 20 repetitions, median, p95, peak RSS and
history bytes in normal and optimized modes. No measured gains claimed.

## Alternatives considered

File-based filtering misses consumers across modules. Previous coverage
misses branches newly reachable after an edit. Use conservative static
dependencies even when this selects more tests.

## Decisions

- `--affected` is for local work. CI and release run every selected case.

## Decisions for review

No open question. Approval of the proposal is the remaining decision.

## Validation

Compare every affected run with an isolated ordinary run over edit
sequences. Require zero omitted failures. Change a private helper, default,
provider, teardown, shadowed import, generic instance and protocol target.
Verify row additions, renames, removal, filters, empty selections, warm
cache, corrupt cache, cancellation, parallel jobs, failed cleanup and
report counts. Run on each native target in both optimization modes.

## Not included

No speculative prediction, shared remote result store, watch daemon,
coverage merging or reduced release gate.

## Delivery and references

Deliver explanation-only comparisons first, then enable reuse. Depends
on [test identity](122-unified-test-api.md) and [execution edges](127-incremental.md).

## Revision history

### Update — 2027-01-02

Review before approval. Reuse now also skips code generation of a file whose cases are all reusable, since compiling dominates a test run. Purity analysis (SEP-046) defines eligibility, and the sanitizer, coverage and optimization modes are part of the key. Kept the design references on Sigil specifications. Compatibility: none, the proposal is not implemented.

Recorded the answers of the review under Decisions. The status stays proposed.
