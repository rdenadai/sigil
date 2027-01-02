# Sigil Enhancement Proposals

[Browse the index](#sep-index) · [Write a proposal](TEMPLATE.md) ·
[Review a design](#acceptance-checklist) · [Check an implementation](#implementation-checklist)

A Sigil Enhancement Proposal (SEP) records a design, the reasoning behind it
and its delivery status. For features you can use today, see the
[language guide](../lang/README.md) and the [feature index](../lang/features.md).

## Status vocabulary

| Status | Meaning |
| --- | --- |
| `proposed` | Under review. The API and its examples can change. |
| `accepted` | The design is approved and awaits implementation. |
| `in-progress` | Implementation has started. No usable subset has been released yet. |
| `partial` | A documented subset works end to end. The SEP identifies what is missing. |
| `implemented` | The full contract works on the supported baseline. |
| `reserved` | A name or language construct is set aside for future use. |
| `deferred` | Work is postponed. Record the reason and the condition for resuming. |
| `rejected` | The design was declined. Preserve the rationale and ID. |
| `superseded` | A replacement SEP now owns the contract. Link to its ID. |

## Lifecycle

1. Check the index and open PRs for the next unused three-digit ID.
   Keep existing IDs stable. Gaps can belong to drafts on other branches.
2. Copy [TEMPLATE.md](TEMPLATE.md) to `NNN-short-name.md`. Replace the ID,
   date, title, categories and instructions. Link the issue and submit the
   design as `proposed`. Explain how it relates to existing guarantees.
3. Review each proposal separately, even in a shared PR. Record explicit
   design approval in `approved` and move to `accepted`. Merging a document
   alone does not establish acceptance.
4. Move to `in-progress` when implementation starts. Use `partial` only
   when a working subset can be described and tested. A change can go
   directly to `implemented` when the entire contract ships together.
5. Keep the visible status, frontmatter and generated index in sync.
   When deferring, preserve earlier approval dates. On resumption identify
   the active stage and revisit any changed decisions. Keep historical
   dates when superseding a feature.

### Recording updates

For every change after initial submission, update the current text and append
a note to the proposal in the same commit. Keep one final `## Revision history`
section after the references. Append a `### Update — YYYY-MM-DD` heading
for a new edit date. For another change on the same day, append a bullet
to the existing heading. Keep earlier entries intact and in chronological
order. Explain the change, motivation and impact on callers, with a link
to the decision or evidence when available.

Use the date of the edit, even when documenting an older approval. Keep
`proposed`, `approved` and `implemented` for their original milestones.
The history starts with the first recorded revision. Older proposals may
also include earlier amendments verified against the repository history.
The [template](TEMPLATE.md#revision-history) shows the format.

### Acceptance checklist

- [ ] State the problem, intended users, scope and alternatives.
- [ ] Specify interfaces, defaults, types, effects, ownership, failure cases
      and observable results for a complete example.
- [ ] Identify dependencies, compatibility risks and the implementation path.
      Prefer Sigil where feasible. Justify native integrations under
      [SEP-094](094-native-dependencies.md) and document any proposed exception.
- [ ] Describe validation and, for computational work, runtime and memory
      targets with a reproducible benchmark plan.
- [ ] Resolve design questions, attach required prototype evidence and
      record the approval decision.

### Implementation checklist

- [ ] Deliver the specified behavior across all relevant compiler, library,
      runtime and tooling paths. Document platform limitations.
- [ ] Test normal, invalid and boundary inputs. Check ownership, cancellation
      and cleanup where relevant. Run the planned benchmarks.
- [ ] Update the guide and runnable examples. From `partial` onward, add
      the guide and example links immediately below the status block as in
      [SEP-009](009-collections.md). End each guide page with its SEP links.
      Command SEPs 034–036 have a guide-only exception.
- [ ] Record the completion date, regenerate the index and verify CI.
      Link the evidence and close the tracking issue once its scope is met.

## Frontmatter schema

Use one line per field, plain values and inline lists. The filename prefix,
`sep` and all references use three digits. The H1 supplies the title.
The following is an illustration of the format.

```yaml
---
sep: 119
status: proposed
proposed: 2026-12-28
approved:
implemented:
superseded-by:
categories: [numerical-computing, media]
depends-on: [059]
related: [087]
---
```

- `proposed` records the submission date. `approved` records the design
  decision. `implemented` records full delivery. Use `YYYY-MM-DD` and
  leave dates blank until the event occurs.
- `superseded-by` points to the replacement only for `superseded`.
- `categories` contains one or more topics. A proposal appears under each
  topic and contributes once to the overall count.
- `depends-on` lists direct prerequisites. References must resolve in the
  same checkout and form an acyclic graph. `related` lists other useful
  connections without imposing an implementation order. Use `[]` for an
  empty list. Link a pending cross-branch design in prose until it lands.

Available topics are `fundamentals`, `type-system`, `memory`, `errors`,
`concurrency`, `verification`, `toolchain`, `numerical-computing`, `networking`,
`security`, `filesystem`, `media`, `text`, `testing`, `collections`,
`serialization`, `system`, `metaprogramming` and `databases`.

## Updating the index

Run from the repository root. The [Sigil generator](../../tools/sep_index.sl)
reads the proposal files in this checkout. The first command builds the
tool. The next refreshes only the marked section. The last two verify
the generated content and the guide links.

```sh
bin/sigilc tools/sep_index.sl
tools/build/sep_index
tools/build/sep_index --check
uv run pytest tests/test_guide_status.py -q
```

Commit the updated README with each change to indexed metadata. If parallel
PRs conflict in the generated section, keep the surrounding text and both
markers, then run the generator with all merged proposal files present.

<!-- BEGIN SEP INDEX -->

## Summary

| Status | Count |
| --- | ---: |
| proposed | 11 |
| accepted | 25 |
| in-progress | 0 |
| partial | 1 |
| implemented | 95 |
| reserved | 2 |
| deferred | 0 |
| rejected | 0 |
| superseded | 0 |
| **Total** | **134** |

## Categories

| Category | Proposals |
| --- | --- |
| fundamentals | [001](001-comments-and-layout.md), [002](002-variables.md), [003](003-primitive-types.md), [004](004-operators.md), [005](005-strings.md), [006](006-control-flow.md), [007](007-functions.md), [008](008-builtins.md), [009](009-collections.md), [010](010-ranges.md), [011](011-pipe.md), [013](013-modules.md), [015](015-match.md), [018](018-result-and-try.md), [019](019-junctions.md), [020](020-custom-numeric-literals.md), [031](031-numeric-literal-separators.md), [032](032-chained-comparisons.md), [033](033-surface-ergonomics.md), [042](042-standard-library-modules.md), [123](123-dependency-injection-and-managed-resources.md), [124](124-automatic-tail-recursion-elimination.md), [134](134-doc-comments.md) |
| type-system | [003](003-primitive-types.md), [012](012-classes.md), [016](016-records.md), [017](017-protocols.md), [021](021-generics.md), [022](022-effects.md), [025](025-linear-types.md), [030](030-row-polymorphism.md), [043](043-union-type-patterns.md), [046](046-pure-functions.md), [048](048-refinement-types.md), [049](049-sum-types.md), [050](050-gadts.md), [052](052-simd-vector-types.md), [058](058-core-protocols.md), [086](086-methods-as-values.md), [095](095-complex-numbers-as-elements.md), [105](105-matrix-scalar-mapping.md), [119](119-union-type-syntax.md), [120](120-closed-error-sets.md), [123](123-dependency-injection-and-managed-resources.md), [133](133-external-derivation.md) |
| memory | [024](024-regions.md), [025](025-linear-types.md), [045](045-workers-and-isolates.md), [053](053-persistent-collections.md), [092](092-weak-references.md), [124](124-automatic-tail-recursion-elimination.md), [131](131-ownership-inference.md) |
| errors | [018](018-result-and-try.md), [028](028-iterator-values-and-consumption.md), [029](029-lazy-pipeline-operations.md), [034](034-structured-diagnostics.md), [061](061-errors-of-the-standard-library.md), [068](068-time-limits.md), [101](101-lazy-iterator-adapters.md), [120](120-closed-error-sets.md), [123](123-dependency-injection-and-managed-resources.md), [132](132-offline-guides.md) |
| concurrency | [023](023-async-await.md), [040](040-concurrent-executor-and-async-io.md), [041](041-generators-and-yield.md), [044](044-process.md), [045](045-workers-and-isolates.md), [064](064-tcp-servers.md), [068](068-time-limits.md), [069](069-stopping-a-service.md), [070](070-worker-pools.md), [082](082-http.md), [093](093-groups-of-tasks.md), [112](112-asynchronous-udp-datagrams.md), [113](113-typed-dns-queries.md), [114](114-task-local-async-locks.md), [123](123-dependency-injection-and-managed-resources.md), [130](130-fault-injection.md) |
| verification | [022](022-effects.md), [046](046-pure-functions.md), [047](047-design-by-contract.md), [048](048-refinement-types.md), [054](054-property-based-testing.md), [055](055-static-verification.md), [122](122-unified-test-api.md), [129](129-model-checking.md) |
| toolchain | [013](013-modules.md), [026](026-hot-reload.md), [034](034-structured-diagnostics.md), [035](035-formatter.md), [036](036-linter.md), [037](037-test-runner.md), [038](038-ffi.md), [039](039-package-manager.md), [042](042-standard-library-modules.md), [051](051-compile-time-execution.md), [055](055-static-verification.md), [094](094-native-dependencies.md), [097](097-fast-matrix-products.md), [099](099-self-hosted-toolchain.md), [100](100-typed-command-line-options.md), [121](121-sigil-factory.md), [122](122-unified-test-api.md), [124](124-automatic-tail-recursion-elimination.md), [127](127-incremental.md), [128](128-affected-tests.md), [131](131-ownership-inference.md), [132](132-offline-guides.md), [133](133-external-derivation.md), [134](134-doc-comments.md) |
| numerical-computing | [020](020-custom-numeric-literals.md), [052](052-simd-vector-types.md), [059](059-numeric-matrices.md), [060](060-time-and-random.md), [087](087-statistics.md), [088](088-series-of-measurements.md), [089](089-linear-algebra.md), [090](090-neighbors-and-clusters.md), [091](091-fuzzy-logic.md), [095](095-complex-numbers-as-elements.md), [096](096-fourier-transforms.md), [097](097-fast-matrix-products.md), [098](098-decompositions.md), [102](102-scalar-math-and-checked-integers.md), [103](103-seeded-random-distributions.md), [105](105-matrix-scalar-mapping.md), [106](106-matrix-axis-statistics-and-histograms.md), [115](115-still-image-png.md), [117](117-sampled-audio-analysis.md), [126](126-gpu-compute.md) |
| networking | [064](064-tcp-servers.md), [072](072-tls.md), [081](081-urls.md), [082](082-http.md), [104](104-ip-addresses-and-cidr.md), [112](112-asynchronous-udp-datagrams.md), [113](113-typed-dns-queries.md) |
| security | [072](072-tls.md), [084](084-digests-and-passwords.md), [111](111-authenticated-encryption.md) |
| filesystem | [056](056-files-and-io-buffers.md), [076](076-gzip.md), [077](077-archives.md), [108](108-filesystem-links-and-space.md), [110](110-test-snapshots.md), [130](130-fault-injection.md) |
| media | [115](115-still-image-png.md), [116](116-wav-pcm-audio.md), [117](117-sampled-audio-analysis.md) |
| text | [005](005-strings.md), [062](062-binary-and-text-encodings.md), [066](066-csv.md), [071](071-text-operations.md), [073](073-regular-expressions.md), [081](081-urls.md), [107](107-unicode-normalization-and-graphemes.md), [109](109-terminal-capabilities.md), [118](118-unicode-word-token-spans.md) |
| testing | [037](037-test-runner.md), [054](054-property-based-testing.md), [103](103-seeded-random-distributions.md), [110](110-test-snapshots.md), [121](121-sigil-factory.md), [122](122-unified-test-api.md), [128](128-affected-tests.md), [129](129-model-checking.md), [130](130-fault-injection.md) |
| collections | [009](009-collections.md), [010](010-ranges.md), [019](019-junctions.md), [028](028-iterator-values-and-consumption.md), [029](029-lazy-pipeline-operations.md), [041](041-generators-and-yield.md), [053](053-persistent-collections.md), [079](079-one-rule-for-get-and-remove.md), [080](080-more-collections.md), [101](101-lazy-iterator-adapters.md), [118](118-unicode-word-token-spans.md) |
| serialization | [062](062-binary-and-text-encodings.md), [063](063-json.md), [065](065-toml.md), [066](066-csv.md), [067](067-dates.md), [074](074-uuids.md), [076](076-gzip.md), [077](077-archives.md), [085](085-binary-data.md), [111](111-authenticated-encryption.md), [115](115-still-image-png.md), [116](116-wav-pcm-audio.md) |
| system | [038](038-ffi.md), [040](040-concurrent-executor-and-async-io.md), [044](044-process.md), [056](056-files-and-io-buffers.md), [057](057-program-arguments-and-environment.md), [060](060-time-and-random.md), [067](067-dates.md), [069](069-stopping-a-service.md), [075](075-settings.md), [083](083-logging.md), [094](094-native-dependencies.md), [100](100-typed-command-line-options.md), [108](108-filesystem-links-and-space.md), [109](109-terminal-capabilities.md), [125](125-machine-resources.md) |
| metaprogramming | [014](014-decorators.md), [027](027-macros.md), [051](051-compile-time-execution.md), [133](133-external-derivation.md) |
| databases | [078](078-sqlite.md) |

## SEP Index

| SEP | Title | Status | Proposed | Approved | Implemented | Superseded by |
| --- | --- | --- | --- | --- | --- | --- |
| [001](001-comments-and-layout.md) | Comments and Layout | implemented | 2026-09-11 | 2026-09-11 | 2026-09-11 |  |
| [002](002-variables.md) | Variables and Constants | implemented | 2026-09-11 | 2026-09-11 | 2026-09-18 |  |
| [003](003-primitive-types.md) | Primitive Types | implemented | 2026-09-11 | 2026-09-11 | 2026-09-23 |  |
| [004](004-operators.md) | Operators and Assignment | implemented | 2026-09-11 | 2026-09-11 | 2026-09-20 |  |
| [005](005-strings.md) | Strings and Bytes | implemented | 2026-09-11 | 2026-09-21 | 2026-09-22 |  |
| [006](006-control-flow.md) | Control Flow | implemented | 2026-09-11 | 2026-09-11 | 2026-09-22 |  |
| [007](007-functions.md) | Functions and Lambdas | implemented | 2026-09-11 | 2026-09-11 | 2026-09-18 |  |
| [008](008-builtins.md) | Built-in Functions | implemented | 2026-09-14 | 2026-09-14 | 2026-09-23 |  |
| [009](009-collections.md) | Collections and Generic Types | implemented | 2026-09-11 | 2026-09-11 | 2026-09-22 |  |
| [010](010-ranges.md) | Ranges | implemented | 2026-09-11 | 2026-09-11 | 2026-09-14 |  |
| [011](011-pipe.md) | Pipe Operator | implemented | 2026-09-11 | 2026-09-11 | 2026-09-14 |  |
| [012](012-classes.md) | Classes | implemented | 2026-09-11 | 2026-09-11 | 2026-09-18 |  |
| [013](013-modules.md) | Modules and Imports | implemented | 2026-09-11 | 2026-09-11 | 2026-09-29 |  |
| [014](014-decorators.md) | Decorators | implemented | 2026-09-11 | 2026-09-23 | 2026-10-03 |  |
| [015](015-match.md) | Match | implemented | 2026-09-11 | 2026-09-12 | 2026-09-22 |  |
| [016](016-records.md) | Records | implemented | 2026-09-11 | 2026-09-18 | 2026-09-18 |  |
| [017](017-protocols.md) | Protocols | implemented | 2026-09-11 | 2026-09-11 | 2026-09-18 |  |
| [018](018-result-and-try.md) | Result and Try | implemented | 2026-09-11 | 2026-09-12 | 2026-09-24 |  |
| [019](019-junctions.md) | Junctions | implemented | 2026-09-11 | 2026-10-06 | 2026-10-22 |  |
| [020](020-custom-numeric-literals.md) | Custom Numeric Literals | implemented | 2026-09-11 | 2026-10-07 | 2026-10-07 |  |
| [021](021-generics.md) | Generics | implemented | 2026-09-15 | 2026-09-15 | 2026-09-22 |  |
| [022](022-effects.md) | Algebraic Effects | implemented | 2026-09-11 | 2026-10-08 | 2026-12-17 |  |
| [023](023-async-await.md) | Async and Await | implemented | 2026-09-11 | 2026-10-08 | 2026-12-22 |  |
| [024](024-regions.md) | Regions and Cleanup | reserved | 2026-09-11 |  |  |  |
| [025](025-linear-types.md) | Linear and Affine Values | implemented | 2026-09-11 | 2026-12-23 | 2026-12-23 |  |
| [026](026-hot-reload.md) | Hot Reload | reserved | 2026-09-11 |  |  |  |
| [027](027-macros.md) | Hygienic Macros | proposed | 2026-09-11 |  |  |  |
| [028](028-iterator-values-and-consumption.md) | Iterator Values and Consumption | implemented | 2026-09-21 | 2026-09-22 | 2026-09-29 |  |
| [029](029-lazy-pipeline-operations.md) | Lazy Pipeline Operations | implemented | 2026-09-21 | 2026-09-22 | 2026-09-29 |  |
| [030](030-row-polymorphism.md) | Row Polymorphism | implemented | 2026-09-21 | 2026-12-18 | 2026-12-18 |  |
| [031](031-numeric-literal-separators.md) | Numeric Literal Separators | implemented | 2026-09-22 | 2026-09-23 | 2026-09-28 |  |
| [032](032-chained-comparisons.md) | Chained Comparisons | implemented | 2026-09-22 | 2026-10-05 | 2026-10-05 |  |
| [033](033-surface-ergonomics.md) | Surface Ergonomics | implemented | 2026-09-22 | 2026-11-04 | 2026-12-17 |  |
| [034](034-structured-diagnostics.md) | Structured Type Diagnostics | implemented | 2026-09-22 | 2026-09-23 | 2026-12-17 |  |
| [035](035-formatter.md) | Built-in Formatter | implemented | 2026-09-22 | 2026-12-18 | 2026-12-18 |  |
| [036](036-linter.md) | Built-in Linter | implemented | 2026-09-22 | 2026-12-18 | 2026-12-18 |  |
| [037](037-test-runner.md) | Built-in Test Runner | implemented | 2026-09-22 | 2026-12-18 | 2026-12-18 |  |
| [038](038-ffi.md) | Foreign Function Interface | implemented | 2026-09-22 | 2026-12-18 | 2026-12-22 |  |
| [039](039-package-manager.md) | Package Manager and Single-File Scripts | implemented | 2026-09-22 | 2026-12-18 | 2026-12-23 |  |
| [040](040-concurrent-executor-and-async-io.md) | Concurrent Executor and Async I/O | implemented | 2026-10-08 | 2026-12-18 | 2026-12-22 |  |
| [041](041-generators-and-yield.md) | Generators and Yield | implemented | 2026-10-08 | 2026-12-18 | 2026-12-18 |  |
| [042](042-standard-library-modules.md) | Standard Library Modules | implemented | 2026-12-16 | 2026-12-17 | 2026-12-18 |  |
| [043](043-union-type-patterns.md) | Union Type Patterns | implemented | 2026-12-17 | 2026-12-17 | 2026-12-17 |  |
| [044](044-process.md) | Child Processes and Shared Buffers | implemented | 2026-12-18 | 2026-12-18 | 2026-12-23 |  |
| [045](045-workers-and-isolates.md) | Workers and Isolates | implemented | 2026-12-18 | 2026-12-18 | 2026-12-23 |  |
| [046](046-pure-functions.md) | Pure Functions | implemented | 2026-12-19 | 2026-12-23 | 2026-12-23 |  |
| [047](047-design-by-contract.md) | Design by Contract | implemented | 2026-12-19 | 2026-12-23 | 2026-12-24 |  |
| [048](048-refinement-types.md) | Refinement Types and Type Aliases | implemented | 2026-12-19 | 2026-12-23 | 2026-12-24 |  |
| [049](049-sum-types.md) | Sum Types | implemented | 2026-12-19 | 2026-12-23 | 2026-12-23 |  |
| [050](050-gadts.md) | GADTs | implemented | 2026-12-19 | 2026-12-23 | 2026-12-24 |  |
| [051](051-compile-time-execution.md) | Compile-Time Execution | implemented | 2026-12-19 | 2026-12-23 | 2026-12-24 |  |
| [052](052-simd-vector-types.md) | SIMD and Vector Types | proposed | 2026-12-19 |  |  |  |
| [053](053-persistent-collections.md) | Persistent Collections | implemented | 2026-12-19 | 2026-12-23 | 2026-12-24 |  |
| [054](054-property-based-testing.md) | Property-Based Testing | implemented | 2026-12-19 | 2026-12-23 | 2026-12-24 |  |
| [055](055-static-verification.md) | Static Verification | implemented | 2026-12-19 | 2026-12-23 | 2026-12-24 |  |
| [056](056-files-and-io-buffers.md) | Files, Paths, and I/O Buffers | implemented | 2026-12-19 | 2026-12-19 | 2026-12-20 |  |
| [057](057-program-arguments-and-environment.md) | Program Arguments and Environment | implemented | 2026-12-22 | 2026-12-22 | 2026-12-22 |  |
| [058](058-core-protocols.md) | Core Protocols | implemented | 2026-12-23 | 2026-12-23 | 2026-12-24 |  |
| [059](059-numeric-matrices.md) | Numeric Arrays and Matrices | implemented | 2026-12-23 | 2026-12-23 | 2026-12-24 |  |
| [060](060-time-and-random.md) | Time and Random Numbers | implemented | 2026-12-24 | 2026-12-24 | 2026-12-24 |  |
| [061](061-errors-of-the-standard-library.md) | Errors of the Standard Library | implemented | 2026-12-24 | 2026-12-24 | 2026-12-24 |  |
| [062](062-binary-and-text-encodings.md) | Binary and Text Encodings | implemented | 2026-12-24 | 2026-12-24 | 2026-12-24 |  |
| [063](063-json.md) | JSON | implemented | 2026-12-24 | 2026-12-24 | 2026-12-24 |  |
| [064](064-tcp-servers.md) | TCP Servers | implemented | 2026-12-24 | 2026-12-24 | 2026-12-24 |  |
| [065](065-toml.md) | TOML | implemented | 2026-12-24 | 2026-12-24 | 2026-12-24 |  |
| [066](066-csv.md) | CSV | implemented | 2026-12-24 | 2026-12-24 | 2026-12-24 |  |
| [067](067-dates.md) | Dates | implemented | 2026-12-24 | 2026-12-24 | 2026-12-25 |  |
| [068](068-time-limits.md) | Time Limits for Tasks | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [069](069-stopping-a-service.md) | Stopping a Service | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [070](070-worker-pools.md) | Worker Pools | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [071](071-text-operations.md) | Text Operations | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [072](072-tls.md) | TLS | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [073](073-regular-expressions.md) | Regular Expressions | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [074](074-uuids.md) | UUIDs | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [075](075-settings.md) | Settings | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [076](076-gzip.md) | Gzip | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [077](077-archives.md) | ZIP and TAR Archives | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [078](078-sqlite.md) | SQLite | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [079](079-one-rule-for-get-and-remove.md) | One Rule for `get` and `remove` | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [080](080-more-collections.md) | More Collections | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [081](081-urls.md) | URLs | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [082](082-http.md) | HTTP | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [083](083-logging.md) | Logging | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [084](084-digests-and-passwords.md) | Digests and Passwords | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [085](085-binary-data.md) | Binary Data | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [086](086-methods-as-values.md) | Methods as Values | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [087](087-statistics.md) | Statistics | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [088](088-series-of-measurements.md) | Series of Measurements | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [089](089-linear-algebra.md) | Linear Algebra | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [090](090-neighbors-and-clusters.md) | Neighbors and Clusters | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [091](091-fuzzy-logic.md) | Fuzzy Logic | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [092](092-weak-references.md) | Weak References | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [093](093-groups-of-tasks.md) | Groups of Tasks | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 |  |
| [094](094-native-dependencies.md) | External Native Dependencies | accepted | 2026-12-26 | 2026-12-26 |  |  |
| [095](095-complex-numbers-as-elements.md) | Complex Numbers as Elements | accepted | 2026-12-26 | 2026-12-26 |  |  |
| [096](096-fourier-transforms.md) | Fourier Transforms | accepted | 2026-12-26 | 2026-12-26 |  |  |
| [097](097-fast-matrix-products.md) | A Faster Matrix Product, Written in Sigil | accepted | 2026-12-26 | 2026-12-26 |  |  |
| [098](098-decompositions.md) | Decompositions | accepted | 2026-12-26 | 2026-12-26 |  |  |
| [099](099-self-hosted-toolchain.md) | Self-hosted toolchain | partial | 2026-12-27 | 2027-01-01 |  |  |
| [100](100-typed-command-line-options.md) | Typed Command-Line Options | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [101](101-lazy-iterator-adapters.md) | Lazy Iterator Adapters | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [102](102-scalar-math-and-checked-integers.md) | Scalar and Matrix Math | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [103](103-seeded-random-distributions.md) | Seeded Random Distributions | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [104](104-ip-addresses-and-cidr.md) | IP Addresses and CIDR Networks | implemented | 2026-12-27 | 2026-12-29 | 2026-12-30 |  |
| [105](105-matrix-scalar-mapping.md) | Transforming Iterators and Matrices | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [106](106-matrix-axis-statistics-and-histograms.md) | Statistics, Regression and Histograms | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [107](107-unicode-normalization-and-graphemes.md) | Unicode Normalization and Graphemes | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [108](108-filesystem-links-and-space.md) | Filesystem Links, Permissions and Space | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [109](109-terminal-capabilities.md) | Terminal Input, Output and Events | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [110](110-test-snapshots.md) | Test Snapshots | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [111](111-authenticated-encryption.md) | Authenticated Encryption | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [112](112-asynchronous-udp-datagrams.md) | Synchronous and Asynchronous UDP Datagrams | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [113](113-typed-dns-queries.md) | Typed DNS Queries | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [114](114-task-local-async-locks.md) | Synchronization Within an Executor | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [115](115-still-image-png.md) | Image Codecs and Pixel Transforms | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [116](116-wav-pcm-audio.md) | WAV Audio Files | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [117](117-sampled-audio-analysis.md) | Signal Processing and Audio Analysis | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [118](118-unicode-word-token-spans.md) | Unicode Word and Sentence Spans | accepted | 2026-12-27 | 2026-12-29 |  |  |
| [119](119-union-type-syntax.md) | Union Type Syntax | implemented | 2026-12-28 | 2026-12-29 | 2026-12-31 |  |
| [120](120-closed-error-sets.md) | Closed Error Sets | implemented | 2026-12-28 | 2026-12-29 | 2026-12-31 |  |
| [121](121-sigil-factory.md) | Sigil Factory | accepted | 2026-12-29 | 2027-01-01 |  |  |
| [122](122-unified-test-api.md) | A Unified Test API | implemented | 2026-12-29 | 2026-12-29 | 2027-01-01 |  |
| [123](123-dependency-injection-and-managed-resources.md) | Dependency Injection and Managed Resources | implemented | 2026-12-29 | 2026-12-29 | 2026-12-31 |  |
| [124](124-automatic-tail-recursion-elimination.md) | Automatic Tail Recursion Elimination | implemented | 2026-12-29 | 2026-12-29 | 2026-12-29 |  |
| [125](125-machine-resources.md) | Resources of the Machine | proposed | 2027-01-01 |  |  |  |
| [126](126-gpu-compute.md) | GPU Compute for Matrix Operations | proposed | 2027-01-01 |  |  |  |
| [127](127-incremental.md) | Incremental Compilation | proposed | 2027-01-02 |  |  |  |
| [128](128-affected-tests.md) | Dependency-Aware Test Execution | proposed | 2027-01-02 |  |  |  |
| [129](129-model-checking.md) | Finite-State Model Checking | proposed | 2027-01-02 |  |  |  |
| [130](130-fault-injection.md) | Deterministic Simulation and Fault Injection | proposed | 2027-01-02 |  |  |  |
| [131](131-ownership-inference.md) | Ownership Inference and Allocation Elimination | proposed | 2027-01-02 |  |  |  |
| [132](132-offline-guides.md) | Offline Documentation and CLI Guides | proposed | 2027-01-02 |  |  |  |
| [133](133-external-derivation.md) | External Protocol Derivation | proposed | 2027-01-02 |  |  |  |
| [134](134-doc-comments.md) | Documentation Comments | accepted | 2027-01-02 | 2027-01-02 |  |  |

## Dependencies and related proposals

| SEP | Depends on | Related |
| --- | --- | --- |
| SEP-001 |  | [035](035-formatter.md) |
| SEP-002 |  | [003](003-primitive-types.md) |
| SEP-003 |  | [004](004-operators.md), [020](020-custom-numeric-literals.md) |
| SEP-004 | [003](003-primitive-types.md) | [032](032-chained-comparisons.md), [059](059-numeric-matrices.md) |
| SEP-005 | [003](003-primitive-types.md) | [071](071-text-operations.md) |
| SEP-006 |  | [015](015-match.md), [028](028-iterator-values-and-consumption.md) |
| SEP-007 |  | [021](021-generics.md), [022](022-effects.md), [086](086-methods-as-values.md) |
| SEP-008 | [003](003-primitive-types.md) | [007](007-functions.md), [058](058-core-protocols.md), [080](080-more-collections.md) |
| SEP-009 | [003](003-primitive-types.md) | [028](028-iterator-values-and-consumption.md), [053](053-persistent-collections.md), [080](080-more-collections.md) |
| SEP-010 | [003](003-primitive-types.md) | [006](006-control-flow.md), [028](028-iterator-values-and-consumption.md) |
| SEP-011 | [007](007-functions.md) | [029](029-lazy-pipeline-operations.md) |
| SEP-012 | [007](007-functions.md) | [017](017-protocols.md), [086](086-methods-as-values.md) |
| SEP-013 |  | [039](039-package-manager.md), [042](042-standard-library-modules.md) |
| SEP-014 | [007](007-functions.md), [012](012-classes.md) | [027](027-macros.md), [058](058-core-protocols.md) |
| SEP-015 | [006](006-control-flow.md) | [043](043-union-type-patterns.md), [049](049-sum-types.md) |
| SEP-016 |  | [030](030-row-polymorphism.md), [049](049-sum-types.md) |
| SEP-017 | [007](007-functions.md) | [012](012-classes.md), [021](021-generics.md), [058](058-core-protocols.md) |
| SEP-018 | [007](007-functions.md) | [028](028-iterator-values-and-consumption.md), [061](061-errors-of-the-standard-library.md) |
| SEP-019 | [004](004-operators.md) | [009](009-collections.md), [022](022-effects.md) |
| SEP-020 | [003](003-primitive-types.md), [013](013-modules.md) | [031](031-numeric-literal-separators.md) |
| SEP-021 | [007](007-functions.md) | [012](012-classes.md), [017](017-protocols.md), [050](050-gadts.md) |
| SEP-022 | [007](007-functions.md) | [023](023-async-await.md), [046](046-pure-functions.md) |
| SEP-023 | [007](007-functions.md) | [022](022-effects.md), [040](040-concurrent-executor-and-async-io.md), [093](093-groups-of-tasks.md) |
| SEP-024 |  | [025](025-linear-types.md) |
| SEP-025 | [002](002-variables.md) | [024](024-regions.md), [038](038-ffi.md) |
| SEP-026 | [002](002-variables.md), [007](007-functions.md) | [013](013-modules.md) |
| SEP-027 | [013](013-modules.md) | [014](014-decorators.md), [051](051-compile-time-execution.md) |
| SEP-028 | [006](006-control-flow.md), [009](009-collections.md), [018](018-result-and-try.md) | [029](029-lazy-pipeline-operations.md), [041](041-generators-and-yield.md) |
| SEP-029 | [011](011-pipe.md), [028](028-iterator-values-and-consumption.md) | [022](022-effects.md), [041](041-generators-and-yield.md), [105](105-matrix-scalar-mapping.md) |
| SEP-030 | [016](016-records.md) | [017](017-protocols.md), [038](038-ffi.md) |
| SEP-031 | [003](003-primitive-types.md) | [020](020-custom-numeric-literals.md) |
| SEP-032 | [004](004-operators.md) | [047](047-design-by-contract.md) |
| SEP-033 | [004](004-operators.md), [009](009-collections.md) | [015](015-match.md), [043](043-union-type-patterns.md) |
| SEP-034 |  | [035](035-formatter.md), [036](036-linter.md) |
| SEP-035 | [001](001-comments-and-layout.md) | [036](036-linter.md), [039](039-package-manager.md) |
| SEP-036 |  | [034](034-structured-diagnostics.md), [035](035-formatter.md), [046](046-pure-functions.md), [124](124-automatic-tail-recursion-elimination.md) |
| SEP-037 | [007](007-functions.md) | [039](039-package-manager.md), [054](054-property-based-testing.md) |
| SEP-038 | [013](013-modules.md) | [025](025-linear-types.md), [094](094-native-dependencies.md) |
| SEP-039 | [013](013-modules.md) | [035](035-formatter.md), [036](036-linter.md), [037](037-test-runner.md) |
| SEP-040 | [023](023-async-await.md) | [044](044-process.md), [056](056-files-and-io-buffers.md), [064](064-tcp-servers.md), [093](093-groups-of-tasks.md) |
| SEP-041 | [028](028-iterator-values-and-consumption.md) | [022](022-effects.md), [040](040-concurrent-executor-and-async-io.md) |
| SEP-042 | [013](013-modules.md) | [039](039-package-manager.md) |
| SEP-043 | [015](015-match.md) | [049](049-sum-types.md), [050](050-gadts.md) |
| SEP-044 | [018](018-result-and-try.md), [040](040-concurrent-executor-and-async-io.md) | [045](045-workers-and-isolates.md), [057](057-program-arguments-and-environment.md) |
| SEP-045 | [040](040-concurrent-executor-and-async-io.md) | [044](044-process.md), [070](070-worker-pools.md) |
| SEP-046 | [022](022-effects.md) | [047](047-design-by-contract.md), [051](051-compile-time-execution.md), [055](055-static-verification.md) |
| SEP-047 | [046](046-pure-functions.md) | [048](048-refinement-types.md), [055](055-static-verification.md) |
| SEP-048 | [046](046-pure-functions.md) | [047](047-design-by-contract.md), [055](055-static-verification.md) |
| SEP-049 | [015](015-match.md) | [016](016-records.md), [043](043-union-type-patterns.md), [050](050-gadts.md) |
| SEP-050 | [021](021-generics.md), [049](049-sum-types.md) | [043](043-union-type-patterns.md), [048](048-refinement-types.md) |
| SEP-051 | [046](046-pure-functions.md) | [027](027-macros.md), [055](055-static-verification.md) |
| SEP-052 | [003](003-primitive-types.md), [004](004-operators.md) | [051](051-compile-time-execution.md), [059](059-numeric-matrices.md) |
| SEP-053 | [009](009-collections.md), [021](021-generics.md) | [045](045-workers-and-isolates.md), [058](058-core-protocols.md) |
| SEP-054 | [037](037-test-runner.md) | [055](055-static-verification.md), [060](060-time-and-random.md) |
| SEP-055 | [046](046-pure-functions.md), [047](047-design-by-contract.md) | [048](048-refinement-types.md), [054](054-property-based-testing.md) |
| SEP-056 | [018](018-result-and-try.md), [040](040-concurrent-executor-and-async-io.md) | [028](028-iterator-values-and-consumption.md), [061](061-errors-of-the-standard-library.md), [085](085-binary-data.md) |
| SEP-057 | [042](042-standard-library-modules.md) | [044](044-process.md), [075](075-settings.md) |
| SEP-058 | [017](017-protocols.md), [021](021-generics.md) | [014](014-decorators.md), [028](028-iterator-values-and-consumption.md), [053](053-persistent-collections.md) |
| SEP-059 | [003](003-primitive-types.md), [009](009-collections.md), [021](021-generics.md) | [052](052-simd-vector-types.md), [087](087-statistics.md), [089](089-linear-algebra.md) |
| SEP-060 | [042](042-standard-library-modules.md) | [054](054-property-based-testing.md), [067](067-dates.md), [068](068-time-limits.md) |
| SEP-061 | [018](018-result-and-try.md), [049](049-sum-types.md) | [056](056-files-and-io-buffers.md), [063](063-json.md) |
| SEP-062 | [005](005-strings.md), [061](061-errors-of-the-standard-library.md) | [085](085-binary-data.md) |
| SEP-063 | [009](009-collections.md), [061](061-errors-of-the-standard-library.md) | [051](051-compile-time-execution.md), [065](065-toml.md), [075](075-settings.md) |
| SEP-064 | [040](040-concurrent-executor-and-async-io.md), [061](061-errors-of-the-standard-library.md) | [068](068-time-limits.md), [072](072-tls.md), [082](082-http.md) |
| SEP-065 | [063](063-json.md) | [039](039-package-manager.md), [067](067-dates.md) |
| SEP-066 | [028](028-iterator-values-and-consumption.md), [061](061-errors-of-the-standard-library.md) | [063](063-json.md) |
| SEP-067 | [060](060-time-and-random.md) | [063](063-json.md), [065](065-toml.md) |
| SEP-068 | [040](040-concurrent-executor-and-async-io.md), [060](060-time-and-random.md) | [064](064-tcp-servers.md), [093](093-groups-of-tasks.md) |
| SEP-069 | [040](040-concurrent-executor-and-async-io.md) | [044](044-process.md), [064](064-tcp-servers.md), [093](093-groups-of-tasks.md) |
| SEP-070 | [045](045-workers-and-isolates.md) | [064](064-tcp-servers.md), [082](082-http.md) |
| SEP-071 | [005](005-strings.md) | [073](073-regular-expressions.md) |
| SEP-072 | [064](064-tcp-servers.md) | [082](082-http.md), [094](094-native-dependencies.md) |
| SEP-073 | [005](005-strings.md) | [071](071-text-operations.md) |
| SEP-074 | [042](042-standard-library-modules.md) | [048](048-refinement-types.md), [060](060-time-and-random.md) |
| SEP-075 | [057](057-program-arguments-and-environment.md), [063](063-json.md) | [067](067-dates.md), [083](083-logging.md) |
| SEP-076 | [056](056-files-and-io-buffers.md) | [077](077-archives.md), [082](082-http.md) |
| SEP-077 | [056](056-files-and-io-buffers.md), [076](076-gzip.md) |  |
| SEP-078 | [061](061-errors-of-the-standard-library.md) | [063](063-json.md), [094](094-native-dependencies.md) |
| SEP-079 | [009](009-collections.md) | [063](063-json.md), [080](080-more-collections.md) |
| SEP-080 | [079](079-one-rule-for-get-and-remove.md) | [053](053-persistent-collections.md), [081](081-urls.md) |
| SEP-081 | [005](005-strings.md), [080](080-more-collections.md) | [082](082-http.md) |
| SEP-082 | [064](064-tcp-servers.md), [068](068-time-limits.md), [072](072-tls.md), [076](076-gzip.md), [081](081-urls.md) | [069](069-stopping-a-service.md), [070](070-worker-pools.md) |
| SEP-083 | [042](042-standard-library-modules.md) | [057](057-program-arguments-and-environment.md), [075](075-settings.md) |
| SEP-084 | [042](042-standard-library-modules.md) | [070](070-worker-pools.md), [094](094-native-dependencies.md) |
| SEP-085 | [009](009-collections.md), [018](018-result-and-try.md) | [056](056-files-and-io-buffers.md), [062](062-binary-and-text-encodings.md) |
| SEP-086 | [007](007-functions.md), [012](012-classes.md) | [017](017-protocols.md), [021](021-generics.md) |
| SEP-087 | [059](059-numeric-matrices.md) | [088](088-series-of-measurements.md), [090](090-neighbors-and-clusters.md) |
| SEP-088 | [059](059-numeric-matrices.md) | [087](087-statistics.md), [096](096-fourier-transforms.md) |
| SEP-089 | [059](059-numeric-matrices.md) | [097](097-fast-matrix-products.md), [098](098-decompositions.md) |
| SEP-090 | [087](087-statistics.md) | [059](059-numeric-matrices.md) |
| SEP-091 | [059](059-numeric-matrices.md) | [087](087-statistics.md) |
| SEP-092 | [012](012-classes.md) | [025](025-linear-types.md), [036](036-linter.md) |
| SEP-093 | [040](040-concurrent-executor-and-async-io.md) | [068](068-time-limits.md), [069](069-stopping-a-service.md) |
| SEP-094 |  | [038](038-ffi.md), [072](072-tls.md), [078](078-sqlite.md), [084](084-digests-and-passwords.md) |
| SEP-095 | [003](003-primitive-types.md), [009](009-collections.md), [059](059-numeric-matrices.md) | [089](089-linear-algebra.md), [096](096-fourier-transforms.md), [098](098-decompositions.md) |
| SEP-096 | [095](095-complex-numbers-as-elements.md) | [088](088-series-of-measurements.md), [097](097-fast-matrix-products.md) |
| SEP-097 | [059](059-numeric-matrices.md) | [096](096-fourier-transforms.md), [098](098-decompositions.md) |
| SEP-098 | [089](089-linear-algebra.md), [097](097-fast-matrix-products.md) | [095](095-complex-numbers-as-elements.md) |
| SEP-099 |  | [094](094-native-dependencies.md) |
| SEP-100 | [016](016-records.md), [018](018-result-and-try.md), [057](057-program-arguments-and-environment.md), [058](058-core-protocols.md) | [051](051-compile-time-execution.md), [063](063-json.md), [075](075-settings.md) |
| SEP-101 | [028](028-iterator-values-and-consumption.md), [029](029-lazy-pipeline-operations.md), [058](058-core-protocols.md) | [018](018-result-and-try.md), [041](041-generators-and-yield.md) |
| SEP-102 | [018](018-result-and-try.md), [059](059-numeric-matrices.md) | [087](087-statistics.md), [089](089-linear-algebra.md) |
| SEP-103 | [060](060-time-and-random.md) | [054](054-property-based-testing.md), [102](102-scalar-math-and-checked-integers.md) |
| SEP-104 | [018](018-result-and-try.md), [028](028-iterator-values-and-consumption.md) | [064](064-tcp-servers.md), [081](081-urls.md) |
| SEP-105 | [029](029-lazy-pipeline-operations.md), [046](046-pure-functions.md), [059](059-numeric-matrices.md), [095](095-complex-numbers-as-elements.md) | [018](018-result-and-try.md), [021](021-generics.md) |
| SEP-106 | [059](059-numeric-matrices.md), [087](087-statistics.md) | [088](088-series-of-measurements.md), [089](089-linear-algebra.md) |
| SEP-107 | [028](028-iterator-values-and-consumption.md), [071](071-text-operations.md) | [005](005-strings.md), [062](062-binary-and-text-encodings.md) |
| SEP-108 | [056](056-files-and-io-buffers.md), [061](061-errors-of-the-standard-library.md) | [044](044-process.md) |
| SEP-109 | [056](056-files-and-io-buffers.md), [061](061-errors-of-the-standard-library.md) | [057](057-program-arguments-and-environment.md), [071](071-text-operations.md) |
| SEP-110 | [037](037-test-runner.md), [056](056-files-and-io-buffers.md) | [054](054-property-based-testing.md), [061](061-errors-of-the-standard-library.md) |
| SEP-111 | [061](061-errors-of-the-standard-library.md), [094](094-native-dependencies.md) | [072](072-tls.md), [084](084-digests-and-passwords.md) |
| SEP-112 | [040](040-concurrent-executor-and-async-io.md), [064](064-tcp-servers.md), [068](068-time-limits.md), [094](094-native-dependencies.md) | [061](061-errors-of-the-standard-library.md), [082](082-http.md) |
| SEP-113 | [040](040-concurrent-executor-and-async-io.md), [064](064-tcp-servers.md), [068](068-time-limits.md), [094](094-native-dependencies.md) | [061](061-errors-of-the-standard-library.md), [112](112-asynchronous-udp-datagrams.md) |
| SEP-114 | [040](040-concurrent-executor-and-async-io.md), [068](068-time-limits.md), [093](093-groups-of-tasks.md) | [045](045-workers-and-isolates.md), [061](061-errors-of-the-standard-library.md) |
| SEP-115 | [056](056-files-and-io-buffers.md), [059](059-numeric-matrices.md), [061](061-errors-of-the-standard-library.md), [094](094-native-dependencies.md) | [085](085-binary-data.md), [116](116-wav-pcm-audio.md) |
| SEP-116 | [059](059-numeric-matrices.md), [085](085-binary-data.md), [115](115-still-image-png.md) | [061](061-errors-of-the-standard-library.md), [117](117-sampled-audio-analysis.md) |
| SEP-117 | [059](059-numeric-matrices.md), [095](095-complex-numbers-as-elements.md), [096](096-fourier-transforms.md) | [088](088-series-of-measurements.md), [116](116-wav-pcm-audio.md) |
| SEP-118 | [028](028-iterator-values-and-consumption.md), [071](071-text-operations.md), [107](107-unicode-normalization-and-graphemes.md) | [005](005-strings.md), [062](062-binary-and-text-encodings.md) |
| SEP-119 | [009](009-collections.md) | [043](043-union-type-patterns.md), [049](049-sum-types.md) |
| SEP-120 | [018](018-result-and-try.md), [043](043-union-type-patterns.md) | [049](049-sum-types.md), [061](061-errors-of-the-standard-library.md), [119](119-union-type-syntax.md) |
| SEP-121 | [044](044-process.md), [056](056-files-and-io-buffers.md), [063](063-json.md) | [037](037-test-runner.md), [069](069-stopping-a-service.md) |
| SEP-122 | [028](028-iterator-values-and-consumption.md), [037](037-test-runner.md), [054](054-property-based-testing.md), [123](123-dependency-injection-and-managed-resources.md) | [013](013-modules.md), [014](014-decorators.md), [022](022-effects.md), [024](024-regions.md), [025](025-linear-types.md), [039](039-package-manager.md), [041](041-generators-and-yield.md), [047](047-design-by-contract.md), [055](055-static-verification.md), [110](110-test-snapshots.md) |
| SEP-123 | [007](007-functions.md), [013](013-modules.md), [018](018-result-and-try.md), [022](022-effects.md), [023](023-async-await.md), [025](025-linear-types.md), [040](040-concurrent-executor-and-async-io.md) | [014](014-decorators.md), [024](024-regions.md), [028](028-iterator-values-and-consumption.md), [041](041-generators-and-yield.md), [046](046-pure-functions.md), [047](047-design-by-contract.md), [082](082-http.md), [093](093-groups-of-tasks.md), [120](120-closed-error-sets.md) |
| SEP-124 | [006](006-control-flow.md), [007](007-functions.md), [036](036-linter.md), [047](047-design-by-contract.md), [055](055-static-verification.md) | [011](011-pipe.md), [014](014-decorators.md), [018](018-result-and-try.md), [021](021-generics.md), [022](022-effects.md), [023](023-async-await.md), [025](025-linear-types.md), [034](034-structured-diagnostics.md), [041](041-generators-and-yield.md), [046](046-pure-functions.md), [048](048-refinement-types.md), [051](051-compile-time-execution.md), [092](092-weak-references.md), [122](122-unified-test-api.md), [123](123-dependency-injection-and-managed-resources.md) |
| SEP-125 | [061](061-errors-of-the-standard-library.md) | [044](044-process.md), [057](057-program-arguments-and-environment.md), [108](108-filesystem-links-and-space.md) |
| SEP-126 | [059](059-numeric-matrices.md), [094](094-native-dependencies.md), [125](125-machine-resources.md) | [061](061-errors-of-the-standard-library.md), [087](087-statistics.md) |
| SEP-127 | [013](013-modules.md), [099](099-self-hosted-toolchain.md) | [022](022-effects.md), [034](034-structured-diagnostics.md), [051](051-compile-time-execution.md), [055](055-static-verification.md), [123](123-dependency-injection-and-managed-resources.md) |
| SEP-128 | [122](122-unified-test-api.md), [127](127-incremental.md) | [054](054-property-based-testing.md), [055](055-static-verification.md), [110](110-test-snapshots.md), [123](123-dependency-injection-and-managed-resources.md) |
| SEP-129 | [046](046-pure-functions.md), [049](049-sum-types.md), [122](122-unified-test-api.md) | [047](047-design-by-contract.md), [054](054-property-based-testing.md), [055](055-static-verification.md), [093](093-groups-of-tasks.md) |
| SEP-130 | [061](061-errors-of-the-standard-library.md), [123](123-dependency-injection-and-managed-resources.md) | [056](056-files-and-io-buffers.md), [060](060-time-and-random.md), [068](068-time-limits.md), [122](122-unified-test-api.md) |
| SEP-131 | [025](025-linear-types.md), [099](099-self-hosted-toolchain.md) | [024](024-regions.md), [038](038-ffi.md), [045](045-workers-and-isolates.md), [053](053-persistent-collections.md), [092](092-weak-references.md), [123](123-dependency-injection-and-managed-resources.md), [124](124-automatic-tail-recursion-elimination.md) |
| SEP-132 | [034](034-structured-diagnostics.md), [042](042-standard-library-modules.md), [099](099-self-hosted-toolchain.md), [134](134-doc-comments.md) | [013](013-modules.md), [037](037-test-runner.md), [094](094-native-dependencies.md), [122](122-unified-test-api.md) |
| SEP-133 | [013](013-modules.md), [017](017-protocols.md), [046](046-pure-functions.md), [051](051-compile-time-execution.md), [058](058-core-protocols.md) | [014](014-decorators.md), [016](016-records.md), [021](021-generics.md), [027](027-macros.md), [034](034-structured-diagnostics.md), [049](049-sum-types.md), [063](063-json.md), [075](075-settings.md), [078](078-sqlite.md), [099](099-self-hosted-toolchain.md) |
| SEP-134 | [099](099-self-hosted-toolchain.md) | [036](036-linter.md), [132](132-offline-guides.md), [133](133-external-derivation.md) |

<!-- END SEP INDEX -->

## Platforms

The baseline for implemented features is Linux. Record any gaps on macOS
and Windows in the status block of the relevant proposal.

## Examples in proposals

Examples illustrate a contract. Passing the parser alone does not establish
type correctness or runtime behavior. Exercise existing language features
with typed substitutes when a proposed API is unavailable. Put runnable
examples in [docs/examples](../examples/README.md) with expectations in
`tests/test_examples.py` and `tests/e2e/test_example_programs.py`.
