---
sep: 000
status: proposed
proposed: YYYY-MM-DD
approved:
implemented:
superseded-by:
categories: [fundamentals]
depends-on: []
related: []
---

# Feature Name

> **Status:** proposed. Tracks #NNN.

<!-- Replace 000, the date, category and issue. Use inline lists of three-digit
IDs. Remove these instructions and replace the prompts before submitting. -->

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

| Question | Recommendation and trade-off | Decision or evidence still needed |
| --- | --- | --- |
| Which default should callers get? | Explain the common case. | Link the decision or describe the experiment. |

Resolve each open question using the [acceptance checklist](README.md#acceptance-checklist).
Record the approval date and link the decision. Keep implementation progress
separate from design approval.

## Validation

Specify positive, negative and boundary cases, independent oracles, properties
and regression tests. Cover relevant compiler backends and platforms. Include
resource cleanup and dependency failures where applicable.

## Not included

Name adjacent work that belongs elsewhere and any deferred features.

## Delivery and references

Link related SEPs and primary specifications. For partial delivery, list
available behavior and gaps. Add guide and example links directly below
the status block as described in the [lifecycle](README.md#lifecycle).
Use the [implementation checklist](README.md#implementation-checklist)
before recording completion. Regenerate the [index](README.md#updating-the-index).

## Revision history

<!-- Omit this section on first submission. When revising the proposal,
keep it last, replace the placeholders and preserve previous entries.
Append one heading per edit date and one bullet per change, oldest first.
Use the edit date here, keeping the original milestones in frontmatter. -->

### Update — YYYY-MM-DD

- Describe the change and its reason. State any impact on existing callers
  and link the decision, issue or verification when available.
