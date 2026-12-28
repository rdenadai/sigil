# Sigil Enhancement Proposals

This directory is the single home for every SEP, from `001` onward. It contains
implemented, partial, accepted, proposed, reserved, rejected, and superseded
language designs. SEP IDs are global and stable; they do not depend on the
directory layout or the user-guide reading order.

The user-facing documentation is [`docs/lang/`](../lang/README.md). A proposal
may define behavior before implementation, but that behavior must not be
presented as available language in the user guide until its full compiler
pipeline works.

## Status Vocabulary

| Status | Meaning |
|---|---|
| `proposed` | Submitted; under review. No commitment to implement. |
| `accepted` | Design frozen; implementation in progress. |
| `partial` | Some pipeline stages work; the rest are tracked in the page body. |
| `implemented` | Lexer, parser, analyzer, codegen, and runtime are all in place. |
| `reserved` | Vocabulary exists; parser refuses the feature. |
| `rejected` | Evaluated and intentionally not pursued. |
| `superseded` | Replaced by another SEP. |

## Frontmatter Schema

```yaml
---
sep: 028
status: proposed
proposed: 2026-09-21
approved:
implemented:
superseded-by:
---
```

- `sep`: 3-digit global ID, never reused.
- `status`: one of the values above.
- `proposed`: ISO date the proposal first landed in the repository.
- `approved`: ISO date the design was accepted.
- `implemented`: ISO date the feature reached end-to-end coverage.
- `superseded-by`: replacement SEP ID, when applicable.

The page title is the H1; do not duplicate it in frontmatter.

## Lifecycle

1. Copy [`TEMPLATE.md`](./TEMPLATE.md) and assign the next free global ID.
2. Set `status: proposed` and `proposed:` to today.
3. Discuss the design in a pull request.
4. When implementation starts, set `approved:` and use `accepted` or `partial`.
5. When every compiler stage works, set `status: implemented` and `implemented:`.
6. From `partial` on, add a line under the status block that links the guide page
   and an example, as in [SEP-009](009-collections.md):
   `**Guide:** [Page](../lang/...). **Example:** [...](../examples/...).` The guide
   page names the SEP on its last line. `tests/test_guide_status.py` checks both.
7. Add or update the entry in the index below.

## SEP Index

| SEP | Title | Status | Proposed | Approved | Implemented | Superseded by |
|-----|-------|--------|----------|----------|-------------|---------------|
| [001](001-comments-and-layout.md) | Comments and Layout | implemented | 2026-09-11 | 2026-09-11 | 2026-09-11 | |
| [002](002-variables.md) | Variables and Constants | implemented | 2026-09-11 | 2026-09-11 | 2026-09-18 | |
| [003](003-primitive-types.md) | Primitive Types | implemented | 2026-09-11 | 2026-09-11 | 2026-09-23 | |
| [004](004-operators.md) | Operators and Assignment | implemented | 2026-09-11 | 2026-09-11 | 2026-09-20 | |
| [005](005-strings.md) | Strings and Bytes | implemented | 2026-09-11 | 2026-09-21 | 2026-09-22 | |
| [006](006-control-flow.md) | Control Flow | implemented | 2026-09-11 | 2026-09-11 | 2026-09-22 | |
| [007](007-functions.md) | Functions and Lambdas | implemented | 2026-09-11 | 2026-09-11 | 2026-09-18 | |
| [008](008-builtins.md) | Built-in Functions | implemented | 2026-09-14 | 2026-09-14 | 2026-09-23 | |
| [009](009-collections.md) | Collections and Generic Types | implemented | 2026-09-11 | 2026-09-11 | 2026-09-22 | |
| [010](010-ranges.md) | Ranges | implemented | 2026-09-11 | 2026-09-11 | 2026-09-14 | |
| [011](011-pipe.md) | Pipe Operator | implemented | 2026-09-11 | 2026-09-11 | 2026-09-14 | |
| [012](012-classes.md) | Classes | implemented | 2026-09-11 | 2026-09-11 | 2026-09-18 | |
| [013](013-modules.md) | Modules and Imports | implemented | 2026-09-11 | 2026-09-11 | 2026-09-29 | |
| [014](014-decorators.md) | Decorators | implemented | 2026-09-11 | 2026-09-23 | 2026-10-03 | |
| [015](015-match.md) | Match | implemented | 2026-09-11 | 2026-09-12 | 2026-09-22 | |
| [016](016-records.md) | Records | implemented | 2026-09-11 | 2026-09-18 | 2026-09-18 | |
| [017](017-protocols.md) | Protocols | implemented | 2026-09-11 | 2026-09-11 | 2026-09-18 | |
| [018](018-result-and-try.md) | Result and Try | implemented | 2026-09-11 | 2026-09-12 | 2026-09-24 | |
| [019](019-junctions.md) | Junctions | implemented | 2026-09-11 | 2026-10-06 | 2026-10-22 | |
| [020](020-custom-numeric-literals.md) | Custom Numeric Literals | implemented | 2026-09-11 | 2026-10-07 | 2026-10-07 | |
| [021](021-generics.md) | Generics | implemented | 2026-09-15 | 2026-09-15 | 2026-09-22 | |
| [022](022-effects.md) | Algebraic Effects | implemented | 2026-09-11 | 2026-10-08 | 2026-12-17 | |
| [023](023-async-await.md) | Async and Await | implemented | 2026-09-11 | 2026-10-08 | 2026-12-22 | |
| [024](024-regions.md) | Regions and Cleanup | reserved | 2026-09-11 |  |  | |
| [025](025-linear-types.md) | Linear and Affine Values | implemented | 2026-09-11 | 2026-12-23 | 2026-12-23 | |
| [026](026-hot-reload.md) | Hot Reload | reserved | 2026-09-11 |  |  | |
| [027](027-macros.md) | Hygienic Macros | proposed | 2026-09-11 |  |  | |
| [028](028-iterator-values-and-consumption.md) | Iterator Values and Consumption | implemented | 2026-09-21 | 2026-09-22 | 2026-09-29 | |
| [029](029-lazy-pipeline-operations.md) | Lazy Pipeline Operations | implemented | 2026-09-21 | 2026-09-22 | 2026-09-29 | |
| [030](030-row-polymorphism.md) | Row Polymorphism | implemented | 2026-09-21 | 2026-12-18 | 2026-12-18 | |
| [031](031-numeric-literal-separators.md) | Numeric Literal Separators | implemented | 2026-09-22 | 2026-09-23 | 2026-09-28 | |
| [032](032-chained-comparisons.md) | Chained Comparisons | implemented | 2026-09-22 | 2026-10-05 | 2026-10-05 | |
| [033](033-surface-ergonomics.md) | Surface Ergonomics | implemented | 2026-09-22 | 2026-11-04 | 2026-12-17 | |
| [034](034-structured-diagnostics.md) | Structured Type Diagnostics | implemented | 2026-09-22 | 2026-09-23 | 2026-12-17 | |
| [035](035-formatter.md) | Built-in Formatter | implemented | 2026-09-22 | 2026-12-18 | 2026-12-18 | |
| [036](036-linter.md) | Built-in Linter | implemented | 2026-09-22 | 2026-12-18 | 2026-12-18 | |
| [037](037-test-runner.md) | Built-in Test Runner | implemented | 2026-09-22 | 2026-12-18 | 2026-12-18 | |
| [038](038-ffi.md) | Foreign Function Interface | implemented | 2026-09-22 | 2026-12-18 | 2026-12-22 | |
| [039](039-package-manager.md) | Package Manager and Single-File Scripts | implemented | 2026-09-22 | 2026-12-18 | 2026-12-23 | |
| [040](040-concurrent-executor-and-async-io.md) | Concurrent Executor and Async I/O | implemented | 2026-10-08 | 2026-12-18 | 2026-12-22 | |
| [041](041-generators-and-yield.md) | Generators and Yield | implemented | 2026-10-08 | 2026-12-18 | 2026-12-18 | |
| [042](042-standard-library-modules.md) | Standard Library Modules | implemented | 2026-12-16 | 2026-12-17 | 2026-12-18 | |
| [043](043-union-type-patterns.md) | Union Type Patterns | implemented | 2026-12-17 | 2026-12-17 | 2026-12-17 | |
| [044](044-process.md) | Child Processes and Shared Buffers | implemented | 2026-12-18 | 2026-12-18 | 2026-12-23 | |
| [045](045-workers-and-isolates.md) | Workers and Isolates | implemented | 2026-12-18 | 2026-12-18 | 2026-12-23 | |
| [046](046-pure-functions.md) | Pure Functions | implemented | 2026-12-19 | 2026-12-23 | 2026-12-23 | |
| [047](047-design-by-contract.md) | Design by Contract | implemented | 2026-12-19 | 2026-12-23 | 2026-12-24 | |
| [048](048-refinement-types.md) | Refinement Types and Type Aliases | implemented | 2026-12-19 | 2026-12-23 | 2026-12-24 | |
| [049](049-sum-types.md) | Sum Types | implemented | 2026-12-19 | 2026-12-23 | 2026-12-23 | |
| [050](050-gadts.md) | GADTs | implemented | 2026-12-19 | 2026-12-23 | 2026-12-24 | |
| [051](051-compile-time-execution.md) | Compile-Time Execution | implemented | 2026-12-19 | 2026-12-23 | 2026-12-24 | |
| [052](052-simd-vector-types.md) | SIMD and Vector Types | proposed | 2026-12-19 |  |  | |
| [053](053-persistent-collections.md) | Persistent Collections | implemented | 2026-12-19 | 2026-12-23 | 2026-12-24 | |
| [054](054-property-based-testing.md) | Property-Based Testing | implemented | 2026-12-19 | 2026-12-23 | 2026-12-24 | |
| [055](055-static-verification.md) | Static Verification | implemented | 2026-12-19 | 2026-12-23 | 2026-12-24 | |
| [056](056-files-and-io-buffers.md) | Files, Paths, and I/O Buffers | implemented | 2026-12-19 | 2026-12-19 | 2026-12-20 | |
| [057](057-program-arguments-and-environment.md) | Program Arguments and Environment | implemented | 2026-12-22 | 2026-12-22 | 2026-12-22 | |
| [058](058-core-protocols.md) | Core Protocols | implemented | 2026-12-23 | 2026-12-23 | 2026-12-24 | |
| [059](059-numeric-matrices.md) | Numeric Arrays and Matrices | implemented | 2026-12-23 | 2026-12-23 | 2026-12-24 | |
| [060](060-time-and-random.md) | Time and Random Numbers | implemented | 2026-12-24 | 2026-12-24 | 2026-12-24 | |
| [061](061-errors-of-the-standard-library.md) | Errors of the Standard Library | implemented | 2026-12-24 | 2026-12-24 | 2026-12-24 | |
| [062](062-binary-and-text-encodings.md) | Binary and Text Encodings | implemented | 2026-12-24 | 2026-12-24 | 2026-12-24 | |
| [063](063-json.md) | JSON | implemented | 2026-12-24 | 2026-12-24 | 2026-12-24 | |
| [064](064-tcp-servers.md) | TCP Servers | implemented | 2026-12-24 | 2026-12-24 | 2026-12-24 | |
| [065](065-toml.md) | TOML | implemented | 2026-12-24 | 2026-12-24 | 2026-12-24 | |
| [066](066-csv.md) | CSV | implemented | 2026-12-24 | 2026-12-24 | 2026-12-24 | |
| [067](067-dates.md) | Dates | implemented | 2026-12-24 | 2026-12-24 | 2026-12-25 | |
| [068](068-time-limits.md) | Time Limits for Tasks | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [069](069-stopping-a-service.md) | Stopping a Service | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [093](093-groups-of-tasks.md) | Groups of Tasks | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [070](070-worker-pools.md) | Worker Pools | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [071](071-text-operations.md) | Text Operations | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [072](072-tls.md) | TLS | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [073](073-regular-expressions.md) | Regular Expressions | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [074](074-uuids.md) | UUIDs | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [075](075-settings.md) | Settings | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [076](076-gzip.md) | Gzip | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [077](077-archives.md) | ZIP and TAR Archives | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [078](078-sqlite.md) | SQLite | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [079](079-one-rule-for-get-and-remove.md) | One Rule for `get` and `remove` | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [080](080-more-collections.md) | More Collections | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [081](081-urls.md) | URLs | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [082](082-http.md) | HTTP | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [083](083-logging.md) | Logging | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [084](084-digests-and-passwords.md) | Digests and Passwords | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [085](085-binary-data.md) | Binary Data | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [086](086-methods-as-values.md) | Methods as Values | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [087](087-statistics.md) | Statistics | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [088](088-series-of-measurements.md) | Series of Measurements | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [089](089-linear-algebra.md) | Linear Algebra | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [090](090-neighbors-and-clusters.md) | Neighbors and Clusters | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [091](091-fuzzy-logic.md) | Fuzzy Logic | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [092](092-weak-references.md) | Weak References | implemented | 2026-12-25 | 2026-12-25 | 2026-12-25 | |
| [094](094-native-dependencies.md) | External Native Dependencies | accepted | 2026-12-26 | 2026-12-26 | | |
| [095](095-complex-numbers-as-elements.md) | Complex Numbers as Elements | proposed | 2026-12-26 | | | |
| [096](096-fourier-transforms.md) | Fourier Transforms | proposed | 2026-12-26 | | | |
| [097](097-fast-matrix-products.md) | A Faster Matrix Product, Written in Sigil | proposed | 2026-12-26 | | | |
| [098](098-decompositions.md) | Decompositions | proposed | 2026-12-26 | | | |
| [105](105-matrix-scalar-mapping.md) | Scalar Mapping over Matrices | proposed | 2026-12-27 | | | |
| [106](106-matrix-axis-statistics-and-histograms.md) | Statistics, Regression and Histograms | proposed | 2026-12-27 | | | |
| [107](107-unicode-normalization-and-graphemes.md) | Unicode Normalization and Graphemes | proposed | 2026-12-27 | | | |
| [108](108-filesystem-links-and-space.md) | Filesystem Links, Permissions and Space | proposed | 2026-12-27 | | | |
| [109](109-terminal-capabilities.md) | Terminal Input, Output and Events | proposed | 2026-12-27 | | | |
| [110](110-test-snapshots.md) | Test Snapshots | proposed | 2026-12-27 | | | |

## Platforms

`implemented` means that the feature works on Linux. A SEP whose runtime depends
on the platform says in its status block what is missing on macOS and Windows.

## Examples in proposals

Proposal examples illustrate contracts and may be non-runnable. Runnable user
examples belong in `docs/examples/` and are covered by
`tests/test_examples.py`, including explicit strict xfails while features are
unfinished.

## Proposed evolution: correctness and performance

SEP-046 to SEP-055 propose stronger static guarantees, in the spirit of
Dafny, Liquid Haskell, and Lean, plus two performance and library additions.
Each SEP is useful on its own; SEP-055 is an optional verification track
that strengthens contracts and refinements when a solver can prove them.
Recommended order:

1. [046](046-pure-functions.md) pure functions (implemented). Termination (`decreases`)
   arrives with SEP-055 and is not a prerequisite.
2. [047](047-design-by-contract.md) contracts, with runtime checks (implemented); then
   [055](055-static-verification.md), the optional verification track
   (implemented: `--verify` proves code over integers, enums, records, lists, and strings, `lemma fn` is a proof by
   hand, and `--verify=remove` leaves out the proven checks).
3. [049](049-sum-types.md) sum types: implemented.
4. [048](048-refinement-types.md) refinement types and type aliases (implemented).
5. [054](054-property-based-testing.md) property-based testing (implemented). With `--verify` the
   counterexamples of the solver are its first cases.
6. [051](051-compile-time-execution.md) compile-time execution (implemented).
7. [050](050-gadts.md) GADTs: implemented.
8. [053](053-persistent-collections.md) persistent collections (implemented) and
   [052](052-simd-vector-types.md) SIMD.

## See Also

- [Language guide](../lang/README.md)
- [Feature index](../lang/features.md), from a feature to its SEP
