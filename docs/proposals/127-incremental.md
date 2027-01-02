---
sep: 127
status: proposed
proposed: 2027-01-02
approved:
implemented:
superseded-by:
categories: [toolchain]
depends-on: [013, 099]
related: [022, 034, 051, 055, 123]
---

# Incremental Compilation

> **Status:** proposed. Design only.

## Motivation

Editing one function in a large project should leave unrelated declarations
alone. The native object cache hashes the source of every unit together.
Even a warm object cache does little for someone running `sigil check`.
Give editors and repeated builds a common dependency graph with a clean
build as the reference for every result.

## Proposed interfaces

Add two independent flags to `sigil check PATH` and `sigil build PATH`.

- `--incremental` enables persistent reuse across invocations in the same
  checkout. Initially off. Omitting it retains current object cache policy.
- `--explain-reuse` requires `--incremental`. Write one line per requested
  query to stderr in stable module, declaration and phase order, including
  `hit`, `miss` or `bypass` and the first invalidating dependency. Never
  change stdout, JSON diagnostics or the program. No source text in traces.

No new language syntax, effects or runtime ABI. Use the compiler's user
cache directory with a distinct schema and canonical project root.

One limit covers all compiler caches of the user, 2 GiB by default, since
each checkout and worktree counts as a project. It includes the native
object cache, which today limits each entry and not the total (issue 906).
Evict least recently used inactive generations first. If an entry cannot
fit, compile it normally. `sigil cache` prints the directory and its size,
and `sigil cache clear` removes the entries.

## Complete examples

Save as `prices.sl`. Only the commands with the new flags are prospective.

```sigil
fn subtotal(n: int32) -> int32:
    return n * 10

fn total(n: int32) -> int32:
    return subtotal(n) + 5

fn main() -> None:
    print(total(2))
```

```sh
sigil check prices.sl --incremental
sigil build prices.sl --incremental
./build/prices
```

Expect `25`. Change `10` to `12`, then repeat the build with
`--explain-reuse`. Expect a miss for the body of `subtotal`, a type-check
hit for `total` and stdout `29` from the rebuilt program. Change the
parameter to `string` and the body to `return 12`. Checking must now
point to `subtotal(n)` in `total` exactly as a fresh check does.

## Semantics

Give a query a stable identity from package, module, qualified declaration,
specialization and phase. Fingerprint inputs separately from results.
Record reads during evaluation, including absence of a name and lookup
sets. Revalidate dependencies before trusting the previous result.

1. Retain file tokens and parsed nodes with source positions. On trivia
   edits rebuild positions and diagnostics or invalidate the containing
   declaration. Never replay a stale span.
2. Separate the public semantic summary from the checked body. Include
   inferred effects, protocol candidates, defaults, bounds, exported
   constants, layouts, contracts and provider bindings in summaries.
   Propagate further only when an observed result changes.
3. Record body dependencies for `comptime`, verification, generated
   methods, specialization, inlining and executable behavior. An unchanged
   return type alone cannot validate them. Recompute recursive components
   as a group until summaries stabilize. Fall back to full analysis if
   dependency tracking is incomplete.
4. Include compiler identity, lockfile resolution, target, native inputs,
   runtime ABI and LLVM identity in affected keys, and the optimization,
   sanitizer, coverage, profile and link input settings of the build. Reuse
   object fragments only with complete relocation and optimization inputs.
   Whole-program optimization may conservatively rebuild the entire object.

Persisting can cost more than checking a small program again. Measure the
project size where reuse pays off and report `bypass` below it. The
bootstrap and its reproducibility comparison never reuse. Parallel
compilation (issue 835) may share the graph, and neither depends on the
other.

A reader observes a single input snapshot. Recheck inputs before atomic
publication. Concurrent writers may duplicate work. Never publish partial
results, failed checks or cancelled work. Output order, visibility checks,
warnings, errors and exit status match the ordinary command.

## Error handling

A missing, unreadable, old or corrupt entry is a miss. Bound reads and
validate lengths, digests, ownership and schema before decoding. No shared
writable project cache or remote downloads. Example CLI error on stderr,
exit 2, before touching the cache:

```text
--explain-reuse requires --incremental
```

Preserve the existing check JSON exit convention on source errors.

## Implementation notes

Start in `driver/frontend.sl` with per-module snapshots and a recorder
around name resolution. Persist portable values in Sigil, excluding
pointers and LLVM handles. Add fine-grained analyzer reads next. Export
distinct semantic and execution edges for test selection. Extend
`codegen/llvm/object_cache.sl` last. No new native dependency.

## Performance and memory

For V queries and E reads store O(V + E) metadata plus retained payloads.
A full scan also reads source bytes. Revalidation can visit the whole graph.
Measure a leaf edit, exported signature edit, new overload and clean build
on 100 and 1,000 modules under `tests/benchmarks/incremental/`. Compare
identical check and build commands with the flag off and on. Targets are
at least 2x faster median leaf checks and at most 10% cold overhead.
Record compiler, LLVM, OS, CPU, normal and optimized builds, 20 paired
runs, median, p95, peak RSS and disk usage. These are targets only.

## Alternatives considered

A file timestamp can miss edits. Whole-file content keys are safe with
complete dependencies but invalidate unrelated work. A long-running
daemon adds a second lifetime and is unnecessary for disk reuse.

## Decisions

- One limit of 2 GiB covers the compiler caches of a user, with `sigil cache` and `sigil cache clear`.
- Reuse is opt in, with `--incremental`.

## Decisions for review

No open question. Approval of the proposal is the remaining decision.

## Validation

Compare clean and incremental diagnostics, emitted symbols and program
output after each edit in generated sequences. Include cycles, generic
changes, shadowing, deleted exports, changed default effects, conditional
imports, verification and a changed constant used by another module.
Exercise normal and optimized native builds, mixed targets, stale locks,
parallel writers, interrupted publication, read-only storage and eviction.
A false hit blocks release even when timing targets pass.

## Not included

No background daemon, remote caching, live code replacement or promise of
byte-identical debug objects across different source paths.

## Delivery and references

Deliver the graph, persistent semantic reuse and safe object reuse as
separate milestones. See [modules](013-modules.md), [compile-time
evaluation](051-compile-time-execution.md) and [native toolchain](099-self-hosted-toolchain.md).

## Revision history

### Update — 2027-01-02

Review before approval. The cache limit is now one per user and includes the object cache, with commands to show and clear it. Named the settings that enter the key, added the bypass of small projects and the rules for the bootstrap and parallel builds. Kept the design references on Sigil specifications. Compatibility: none, the proposal is not implemented.

Recorded the answers of the review under Decisions. The status stays proposed.
