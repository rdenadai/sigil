# Python CI

The workflow keeps Ubuntu 24.04 for setup-python's Ubuntu binaries and
the LLVM 21 ASan toolchain. The image digest and LLVM package
version are pinned; other Ubuntu packages follow the signed Noble archives.
LLVM comes from the `llvm-toolchain-noble-21` repository of apt.llvm.org.
Each workflow downloads its key over HTTPS, compares the fingerprint with the
one published on that site and limits the key to that source with `signed-by`.
The repository keeps only its latest build, so a new upload there fails the
install until the version is updated in the four workflows that install LLVM: the tests, the native bootstrap, the
release and the SEP catalog.
When updating Node.js, take the per-architecture archive hashes from its
official release's `SHASUMS256.txt`. For action updates, resolve the public
release tag to a commit and check that Forgejo's action mirror has it.

Every compiler CI run checks Ruff and mypy, runs the fast Python tests and
builds the stage-zero compiler, unoptimized, with its runtime and its
AddressSanitizer archive. The native tests then run against that compiler:
`tests/packages`, `tests/cli`, `tests/formatter`, `tests/linter` and
`tests/test_examples.py` on pull requests, and `tests/e2e` as well on the
nightly schedule and on manual runs. The nightly run tests the newest
`release/*` branch while it has commits that `main` does not have, and `main` otherwise. Pull requests into
`main` or into a release branch run the same checks. The fast selection leaves those
directories out. Python is the test harness there, not the compiler under
test; only the tests that mock the Python toolchain still run it. A merge into
`main` starts no run, so a native regression in `tests/e2e` can stay on `main`
until the next scheduled or manual run. Run the native tests a change touches
locally before opening its pull request, and start a run by hand after a group
of merges. Only Linux x86-64 is supported.

To run the same selection locally, with `<out>` a new path:

```sh
uv run python -m src.frontend.build --with-runtime --llvm-library <libLLVM 21> <out>
bash src/compiler/bootstrap/build-runtime.sh "$PWD" <out>.runtime.asan.a --sanitize=address
SIGIL_STANDALONE_E2E=<out> SIGIL_STANDALONE_PACKAGES=<out> SIGIL_RUNTIME_ARCHIVE=<out>.runtime.a \
  uv run pytest tests/e2e tests/packages tests/cli tests/formatter tests/linter tests/test_examples.py \
  -m "not performance" -n 8
```

The runner shares its machine with the Forgejo server. Test processes and
runtime compile jobs are two less than the CPUs of the container, at most 8.

The fast tests check the compiler sources with and without LLVM using the
Python reference. After the native tests, the job runs the remaining tests
under `tests/frontend` with the native adapters selected. The
[report check](check-native-parity.py) requires representative parser,
analyzer, linker and bootstrap cases. Only the unwritable-lock test may skip,
and only if the runner can write to a read-only directory. Unsupported
architectures fail the build step explicitly.

The [pytest tracer](../../tests/benchmarks/native/trace_compiler.py) records
which executable each native test launches. CI requires direct native calls for
selected legacy and modern commands, C headers and library errors, verification,
project creation, test discovery, formatting and lint diagnostics. Tests
that mock the Python toolchain exercise the reference only and cannot
satisfy these requirements.

The same report covers packages. CI checks for native launches when editing
dependencies, reading or refreshing locks, rejecting a changed cache, resolving
workspace members and publishing to a local test index. A regular fetch cannot
satisfy a required locked fetch. The fixtures use temporary repositories and
caches.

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

CI measures no coverage: the Python compiler is only a reference. Compiler and native execution performance tests
still use it, so they run in separate steps on the nightly and manual runs only.

The native bootstrap does not run for a pull request that changes only Markdown, the documentation check or another
workflow.

The [release workflow](../workflows/release.yml) publishes a commit only after a full run of the tests passed on
it. A local run counts: attach its result to the pull request, then set the commit status `local/full-suite` to
`success` on the commit of the tag (`POST /api/v1/repos/<owner>/<repo>/statuses/<sha>`). The result of a run holds
for another commit only when both have the same tree. Without a local run, start one by hand on the commit. A
nightly run does not count, because it may test a release branch. Until `v1.0.0`, while the language is in
intensive development, a `v0` tag without either one is released with a warning.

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
