# Python CI

The workflow keeps Ubuntu 24.04 for setup-python's Ubuntu binaries and
the existing LLVM 20 ASan toolchain. The image digest and LLVM package
version are pinned; other Ubuntu packages follow the signed Noble archives.
When updating Node.js, take the per-architecture archive hashes from its
official release's `SHASUMS256.txt`. For action updates, resolve the public
release tag to a commit and check that Forgejo's action mirror has it.

Pull requests run the compiler parity suite and skip the full E2E selection (`-m "e2e and not performance"`), the
slowest step, and the checks that read their results. A merge into `main` starts
no run. The nightly schedule and manual runs take the native tests, so a native
regression can stay on `main` until the next of them. Run the native tests a
change touches locally before opening its pull request, and start a run by hand
after a group of merges.

The fast tests check the compiler sources with and without LLVM using the
Python reference. On Linux x86-64 every compiler CI run then builds the
stage-zero compiler with `--unoptimized` and its runtime. It runs the remaining tests under
`tests/frontend` with the native adapters selected. The [report check](check-native-parity.py)
requires representative parser, analyzer, linker and bootstrap cases. Only
the unwritable-lock test may skip, and only if the runner can write to a
read-only directory. Unsupported architectures fail this step explicitly.

The CLI selection runs separately with the Python frontend adapters unset.
The [pytest tracer](../../tests/benchmarks/native/trace_compiler.py) records
which executable each test launches. CI requires direct native calls for
selected legacy and modern commands, C headers and library errors, verification,
project creation, test discovery, formatting and lint diagnostics. Tests
that mock the Python toolchain exercise the reference only and cannot
satisfy these requirements.

The package suite runs with the same tracer and records a separate report.
CI checks for native launches when editing dependencies, reading or refreshing
locks, rejecting a changed cache, resolving workspace members and publishing
to a local test index. A regular fetch cannot satisfy a required locked
fetch. The fixtures use temporary repositories and caches.

On Linux x86-64 the scheduled and manual builds also exercise the installed
bundle. Python produces the initial compiler. From that point the job uses
only the programs listed in [native-path.sh](native-path.sh). The two compiler
stages must reproduce the same object, and two packages must match. After
installation the job runs the [downstream checks](../../src/compiler/bootstrap/test-installed.sh)
against a fresh archive of the same commit so package edits stay out of the
performance checkout.

The [native bootstrap workflow](../workflows/native-bootstrap.yml) starts
from a trusted archive instead. It uses the same restricted toolchain and
downstream checks and verifies the seed digest and revision. Only this path
validates rebuilding without Python from the start.

Fast and native tests write separate Python coverage data files. Coverage.py
instruments spawned Python compiler processes, including those launched and
forked by native-test workers. Before combining the data, CI checks that native coverage
recorded the `python -m src.main` entry point, which importing `src.main` does
not execute. CI reports combined Python coverage in the job log. Compiler
and native execution performance tests run in separate steps without
instrumentation. ASan execution has its own check.

Run the mypy gate locally with `uv run python .forgejo/ci/check-mypy.py`.
The initial baseline records 5,728 errors from mypy 1.18.2 at `baab3d2`.
Each line records a path and error code, followed by diagnostic messages and
their counts. Location changes within a file do not affect the baseline;
new messages and additional occurrences fail even when other errors disappear.
Mypy invocation failures also fail the gate.

After fixing typing errors or deliberately changing mypy versions, run
`uv run python .forgejo/ci/check-mypy.py --write-baseline` and review the
diff before committing. Remove resolved entries so they cannot recur
unnoticed.

## Documentation checks

The [catalog workflow](../workflows/sep-index.yml) covers the root README,
Markdown under `docs/`, proposals and catalog tooling on PRs to `main` or
`docs/sep-*`. The [compiler workflow](../workflows/python-tests.yml) skips
PRs containing only Markdown or the dedicated documentation workflow and
helper. A source file, executable example or manifest in the same PR keeps
the normal compiler checks on `main`. Scheduled and manual runs are unchanged.

Run from the repository root with the actual PR target. Omit the target
to exercise all documentation checks, as in a manual catalog run.

```sh
bash .forgejo/ci/check-docs.sh origin/main
```

The helper checks guide status and links. Proposal or catalog changes add
the generated index check and its regression fixtures. SEP-034 also checks
the diagnostic table. The async guide runs its embedded networking example.
Changes to the helper or its workflow exercise all these checks.

If the index is stale, regenerate it with `tools/build/sep_index`. The checker
never edits the checkout. Its regression fixtures use a temporary directory.
Keep toolchain and action pins in sync across both workflows.
