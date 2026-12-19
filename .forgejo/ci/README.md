# Python CI

The workflow keeps Ubuntu 22.04 for setup-python's Ubuntu binaries and
the existing LLVM 14 ASan toolchain. The image digest and LLVM package
version are pinned; other Ubuntu packages follow the signed Jammy archives.
When updating Node.js, take the per-architecture archive hashes from its
official release's `SHASUMS256.txt`. For action updates, resolve the public
release tag to a commit and check that Forgejo's action mirror has it.

Pull requests skip the native tests listed in `tests/main_only_tests.txt`
(marker `main_only`), the slowest of the suite. Pushes to `main`, the nightly
schedule and manual runs take every native test, so a regression in a skipped
test shows up on `main` within one run of the merge. The native step prints
every test slower than two seconds; refresh the list from a `main` run when
the slowest tests change. Keep the tests the effects ASan check requires off
the list.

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
