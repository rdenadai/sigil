---
sep: 099
status: partial
proposed: 2026-12-27
approved: 2027-01-01
implemented:
superseded-by:
categories: [toolchain]
depends-on: []
related: [094]
---

# Self-hosted toolchain

> **Status:** partial

**Guide:** [Tools](../lang/tools/README.md).

## Motivation

A Sigil installation should build and test programs with one compiler executable
and the native libraries those programs need. The same distribution should be
able to rebuild the compiler from source. This reduces installation requirements
and lets us measure improvements to compile time and memory against the
versioned Python compiler.

## Compiler and command interface

The lexer, parser, analyzer, LLVM code generator and command driver have separate
directories under `src/compiler/sigil`. They compile into one executable. The
driver passes source, AST and semantic data between stages in memory. The code
generator verifies and optimizes IR and emits objects through the LLVM C API in
the same process. The existing runtime remains in C, and the platform linker
links programs and libraries. Module roots, standard imports and project
dependencies follow the existing compiler's rules.

The installed `sigil` command keeps the existing entry points. `sigilc`
preserves the legacy build and check invocation, including the JSON diagnostics
consumed by editors. This proposal changes the implementation of these commands.
The grammar, project metadata and lockfile formats remain governed by their
existing specifications.

```sh
sigil fetch --locked path/to/workspace
sigil build --optimize --build-dir build path/to/project
sigil check --format=json path/to/project/src/main.sl
sigil test --seed 466 --cases 100 tests/properties
sigilc --check --format=json path/to/project/src/main.sl
sigil --version
```

`--version`, on both commands, prints the version from the project metadata,
the source commit and the version of the loaded LLVM library. The first two
are fixed at build time.

Support the existing registry, Git and local sources, script and workspace
dependencies, offline resolution and publish commands. Read previously written
manifests and lockfiles. Preserve CLI exit statuses, diagnostic stages, codes and
spans, test discovery, reproducible property seeds, and the separate options for
static verification and proven-check removal. Format and lint use the same native
source pipeline.

## Bootstrap and distribution

1. Use a pinned Python and llvmlite toolchain to produce the first native seed.
   Record the source revision, platform, runtime and LLVM versions of the build.
2. Publish native seeds with their source revisions and archive digests. Verify
   the digest against trusted release metadata before using a seed, and check its
   revision, platform and runtime compatibility. Record the seed used in the
   resulting release record.
3. Archive the exact target source revision. Build the C runtime and prepare the
   compiler sources using the Sigil build tools. Build stage 1 using the seed,
   then stage 2 using stage 1 against the same inputs. Compare emitted compiler
   objects and check native program behavior.
4. Package the compiler, runtime archive and release metadata. Use a fixed source
   timestamp and deterministic archive settings. Under the same platform and
   pinned toolchain, repeated packaging must produce the same digest. Install the
   verified bundle and test it from a fresh directory.
5. Run the supported build, install, test, native CI and release workflows without
   Python, uv, pytest or llvmlite. The platform toolchain provides LLVM and the
   linker. Optional libraries follow [SEP-094](094-native-dependencies.md).

The native build is authoritative only after the release gates below. During the
transition the pinned Python implementation can serve as stage 0 and as an
independent comparison. After promotion it remains available through the pinned
reference revision. A rollback can publish the previous supported distribution
and use its seed for the next reconstruction.

The checkout launchers `bin/sigil` and `bin/sigilc` run the installation in
`SIGIL_TOOLCHAIN` or `build/installed` and never fall back to the Python
reference. `src/compiler/bootstrap/fetch-release.sh` installs the published
release pinned in `release.txt` after checking its digest and revision.

## Release gates

| Area | Required evidence |
| --- | --- |
| Compiler | Compare tokens, ASTs, semantic results and diagnostics, including spans. Match successful program output, return status and relevant runtime guarantees, including ASan tests for ownership and effects. Cover verification, compile-time evaluation, FFI and all implemented language features. |
| CLI and packages | Exercise build, run, check, format, lint, test and every shipped package command. Test locked, unlocked and offline resolution, malformed inputs, local, Git and registry sources, cache integrity and clean installs. |
| Tests and benchmarks | Run the maintained regression corpus against the standalone compiler, including negative cases. Keep timing opt-in. Compare both compilers with the same pinned corpus, inputs, toolchain and worker counts. Record passing, failing, skipped and unsupported cases, time by phase and peak RSS. |
| Bootstrap | Verify that the published seed builds a compiler that can build itself. Compare native-stage objects and repeated release packages for each supported platform. Run the downstream smoke checks from a fresh directory using the installed bundle. |
| CI and rollout | Make the Python-free workflows ordinary required jobs. Record exact revisions and CI results. Change the default only after the other gates pass and the published artifact passes installation checks. |

Compare the same command on the same inputs and record the compiler and
suite revisions. For checks, distinguish matching acceptance decisions from
exact diagnostics and count unsupported cases separately. For builds, include
compile-time evaluation and compare the generated programs. A rerun of
previous failures measures recoveries. Only a full rerun can also establish
whether previously passing cases still pass.

The PR job runs the native parity selection with a compiler bootstrapped
by Python. Record the seed and the compiler under test separately. Trace
the public CLI cases that exercise both command spellings, verification,
test execution and project creation. Require the expected native commands
for each selected case. Keep tests that mock Python internals separate
from evidence that a native command ran. When the reference changes,
preserve the original diagnostic comparison and repeat the affected
cases against the new revision before rerunning the full corpus.

A check
that parses a deeply nested program must be paired with a build that runs
it, since object emission can exhaust the stack independently. For solver
tests, distinguish a proof conditional on termination from a proof that
also establishes termination. For the release gate, repeat the checks with
the installed compiler built from a trusted native seed.

For package operations, record locked fetches separately from ordinary
fetches. Verify that a changed cache fails and a moved tag leaves the
locked commit unchanged. For C exports, link and run a client against both
the static and shared libraries using the generated header.

Test rollback with two separate installations. Reject mismatched archive
digests, mismatched revisions and attempts to overwrite either installation.
Check that both installations still match their manifests. Build and run
the same program with the candidate, the previous compiler and the candidate
again. Give each run its own cache and build directory. During development,
the bootstrap seed can exercise this procedure. A release must repeat it
with the designated rollback version and the published candidate.

Cold and warm builds use identified cache states. Compare process startup,
compilation, LLVM emission, linking and the generated programs separately.
Performance claims must name the measured corpus, platform, optimization mode and
sample count. Retain the data so later releases can repeat the comparison.

## Migration of the test suite

Promote the compiler and its distribution independently of the language used
to orchestrate comparison tests. The installed commands, including `sigil test`,
and the native release workflow must run without Python. Keep a separate
comparison job that drives both the pinned reference and the native compiler
from the same fixtures. This job may use pytest. A native failure must remain
a failure, with no retry through the reference compiler.

After [SEP-122](122-unified-test-api.md) and
[SEP-123](123-dependency-injection-and-managed-resources.md) provide the
test facilities, port the regression suite in batches. Preserve negative
diagnostics, fixtures, property seeds and coverage. Retire each previous
test only after proving equivalent coverage. Keep the pinned historical
reference available for repeatable comparisons.

## Alternatives considered

- Keeping the Python frontend with Sigil subprocesses can provide incremental
  evidence. It keeps Python in the normal workflow and requires a wire format
  between compiler stages.
- Generating textual LLVM IR or calling LLVM executables for each stage helps
  inspect and test ported code. The production driver uses the LLVM C API to
  share one compilation process from parsing through object emission.
- Rewriting the runtime would introduce separate ABI and performance work.
  The migration uses the current native runtime and keeps its compatibility
  checks in the rollout.

## Open questions

- Confirm the published seed and availability of a Python-free CI runner for
  each supported platform before promotion.
- Decide how long to publish compatibility seeds and which previous release is
  used for the rollback gate after the first native release.
- Set performance budgets after a complete matched reference run. The current
  example measurements provide a baseline for those workloads.

## Status

[PR #657](https://git.rdenadai.dev/rdenadai/sigil/pulls/657) adds the native compiler. On Linux x86-64 it
builds itself to identical stage 2 and stage 3 objects, passes the frontend, end to end, example and performance
tests, and rebuilds, bundles and installs without Python. Release v0.1.0 is published, and the launchers of a checkout use the installed release.
The compiler supports LLVM 21 only. v0.1.0 is the last release with an LLVM 20 archive. Refused
shapes and diagnostic differences are tracked in
[#812](https://git.rdenadai.dev/rdenadai/sigil/issues/812) and
[#813](https://git.rdenadai.dev/rdenadai/sigil/issues/813). Track the rollout in
[issue #466](https://git.rdenadai.dev/rdenadai/sigil/issues/466).

## See also

- [Package manager](039-package-manager.md)
- [Property-based testing](054-property-based-testing.md)
- [Static verification](055-static-verification.md)
- [Native compiler development](../development/native-frontend.md)
- [Native bootstrap and validation](../../src/compiler/bootstrap/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-29

- Separate compiler promotion from the regression suite rewrite so the
  existing tests can measure parity until the new testing API ships.
  The installed compiler and release pipeline remain Python-free.

### Update — 2026-12-30

- Clarify how to report check, build and regression results after the
  [differential audit](https://git.rdenadai.dev/rdenadai/sigil/issues/466#issuecomment-5274)
  found different outcomes for some compile-time conditions. This changes
  the evidence recorded for promotion and leaves language and CLI behavior
  unchanged.
- Document the separate parity and release checks after the
  [PR validation run](https://git.rdenadai.dev/rdenadai/sigil/issues/466#issuecomment-5689).
  Require execution for deep-call regressions and distinguish partial
  proofs in verification results. These checks leave the CLI and
  distribution format unchanged.
- Record direct CLI invocations and preserve comparisons across reference
  fixes after the [paired CLI review](https://git.rdenadai.dev/rdenadai/sigil/issues/466#issuecomment-5706)
  found a test invoking the reference on both sides. This changes the
  evidence required for promotion without changing either command.
- Extend the release checks after the [package and C export comparison](https://git.rdenadai.dev/rdenadai/sigil/issues/466#issuecomment-5805).
  Distinguish locked fetches in the trace, run downstream C clients and
  verify that a failed installation preserves both versions for rollback.
  The package format and the choice of rollback version are unchanged.

### Update — 2026-12-31

- Record the result of the final validation of #657 and the decision to publish v0.1.0 before the native
  compiler becomes the default, because the default changes only after a published artifact passes.
- Add `--version` to the native commands, so that a release and a bug report
  can name the compiler and its source commit. Existing commands and the
  bundle format are unchanged.
- Make the native compiler the default of a checkout: the launchers no longer
  fall back to the Python reference, and a script installs the pinned release.
  A checkout without an installation now fails with instructions, and hosts
  other than Linux x86-64 have no default compiler.
- Require LLVM 21 for the compiler, its bundles and CI, so that one version is
  built and tested before v1.0.0. The scripts no longer select or accept
  LLVM 20; the LLVM 20 archive of v0.1.0 stays published. Tracked in
  [#694](https://git.rdenadai.dev/rdenadai/sigil/issues/694).

### Update — 2027-01-01

- Changed the status from proposed to partial: the compiler written in Sigil is the default and is published
  in releases, while the Python compiler is still in the repository and in parts of the tests.
- Recorded the approval date as the day of this status change, on the decision of the owner of the project.
