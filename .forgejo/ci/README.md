# Python CI

The workflow keeps Ubuntu 24.04 for setup-python's Ubuntu binaries and
the existing LLVM 20 ASan toolchain. The image digest and LLVM package
version are pinned; other Ubuntu packages follow the signed Noble archives.
When updating Node.js, take the per-architecture archive hashes from its
official release's `SHASUMS256.txt`. For action updates, resolve the public
release tag to a commit and check that Forgejo's action mirror has it.

Pull requests skip the native tests (`-m "e2e and not performance"`), the
slowest step, and the checks that read their results. A merge into `main` starts
no run. The nightly schedule and manual runs take the native tests, so a native
regression can stay on `main` until the next of them. Run the native tests a
change touches locally before opening its pull request, and start a run by hand
after a group of merges.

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

## SEP catalog

The separate [catalog workflow](../workflows/sep-index.yml) includes Markdown-only
proposal PRs. It uses the same pinned compiler toolchain and action revisions
as the main workflow. Update those pins together. Run the following from
the repository root to reproduce its checks.

```sh
bin/sigilc tools/sep_index.sl
tools/build/sep_index --check
bash tests/sep_index.sh
uv run pytest tests/test_guide_status.py -q
```

If the index is stale, regenerate it with `tools/build/sep_index`. The checker
never edits the checkout. Its regression fixtures use a temporary directory.
