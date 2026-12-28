---
sep: 000
status: proposed
proposed: 2026-09-21
approved:
implemented:
superseded-by:
---

# Feature Name

> **Status:** proposed

## Motivation

Why this feature belongs in Sigil. What user problem it solves, or what
gap it fills in the language surface.

## Proposed interfaces

List public modules, types, fields, methods and signatures, including defaults,
constraints, return types and effects. Explain units, ranges and ownership.
For syntax changes, show the grammar delta against [sigil.ebnf](../../src/parser/sigil.ebnf).
Distinguish existing behavior from proposed additions.

## Complete examples

Show a small program with imports and observable results. Include a failure
case and a realistic composition with an existing API. Mark any sketches
that depend on another proposal. Check examples with the parser where possible.

## Semantics

Describe type inference, evaluation order, lifetimes, concurrency, cancellation
and boundary cases where relevant. Say which guarantees survive optimization.

## Error handling

Give the error type and stable reasons, diagnostic locations, recovery rules
and any state left after failure. Distinguish analysis errors from runtime
traps and recoverable errors. Include one expected diagnostic.

## Implementation notes

Identify affected compiler phases, library code, runtime hooks and compatibility
requirements. Prefer Sigil when feasible. Justify specialized native libraries,
follow [SEP-094](094-native-dependencies.md) and require each only for programs
using the relevant feature. Explain how to test both with and without it.

## Performance and memory

For computational work, give the expected time and space bounds, representative
inputs, baseline and measurable acceptance criteria. Plan benchmarks under
`tests/benchmarks/` in normal and optimized builds. Record toolchain, platform,
repetitions, timing variation and peak memory with measured results. Keep
estimates separate from measurements.

## Alternatives considered

Explain the main trade-offs and why the chosen interface fits Sigil.

## Decisions for review

Record the selected behavior and rationale. List remaining decisions separately
with a recommendation and what would settle each one. Resolve them before
acceptance. Keep the status and dates consistent with the [index](README.md).

## Validation

Specify positive, negative and boundary cases, independent oracles, properties
and regression tests. Cover relevant compiler backends and platforms. Include
resource cleanup and dependency failures where applicable.

## Not included

Name adjacent work that belongs elsewhere and any deferred features.

## Status and references

Link the tracking issue, related SEPs and primary specifications. When the
status becomes partial or implemented, add the guide and example links below
the status line as required by the [lifecycle](README.md#lifecycle).

## Revision history

<!-- Omit this section on first submission. When revising the proposal,
keep it last, replace the placeholders and preserve previous entries.
Append one heading per edit date and one bullet per change, oldest first.
Use the edit date here, keeping the original milestones in frontmatter. -->

### Update — YYYY-MM-DD

- Describe the change and its reason. State any impact on existing callers
  and link the decision, issue or verification when available.
