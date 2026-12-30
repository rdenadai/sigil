# Paired benchmark runner in Sigil

The runner compares one workload with two compiler executables, validates a known output on every run and emits paired CPU, wall time and peak RSS samples as CSV. It uses GNU time on Linux, alternates order and discards the first pair as warm-up. Use `run` to time generated programs, `build-cold` to time builds in fresh directories or `build-warm` to time builds that reuse their object caches. Choose a workload long enough for GNU time's centisecond resolution.

Pass the saved CSV to `compare summary samples.csv` to report the median
ratio of new to old for CPU time, wall time and peak memory. It uses the same
paired verdict as the reference runner. A difference under 3%, or agreement
in fewer than 90% of pairs, is labelled `noise`. A zero timing sample marks
that metric as `unmeasurable`.

From the repository root, with a native compiler and its runtime archive:

```sh
seed=/absolute/path/to/sigil
scratch=$(mktemp -d)
"$seed" build --optimize --build-dir "$scratch/tools" tests/benchmarks/native/compare.sl
"$scratch/tools/compare" "$seed" "$seed" "$PWD/tests/benchmarks/programs/collatz.sl" \
    "$scratch/programs" collatz 1000 '59542 178' 3
```

This small Collatz case checks the workflow. The reference models supply the expected checksums for larger workloads. The Python benchmark suite also measures individual compiler phases.

Pass `build-cold` or `build-warm` as the last argument and use a fresh build directory for each comparison. The compiler commands use optimized builds, separate XDG cache locations and the same source. Executable output is checked outside the measured build.

From the repository root, validate the maintained benchmark programs with one compiler:

```sh
"$scratch/tools/compare" validate "$seed" "$scratch/smoke"
```

This builds each workload with and without optimization and checks its exit status, checksum and stderr. Append a workload name such as `collatz` to run only that program. The checked-in checksums come from the reference models and are verified against them by the reference test suite. The validation command itself runs without Python.

## Compare the same pytest selection

Use a trusted, installed stage 2 release produced by the isolated bootstrap
and a checkout containing its source commit. The comparison runner lives in
the test suite and uses Python, pytest, xdist and GNU time. The released
compiler and its bootstrap do not depend on the runner.

From the repository root, activate the Python test environment. Choose a new
report directory, a worker count and one or more pytest node IDs. For example:

```sh
source .venv/bin/activate
bash tests/benchmarks/native/compare-suite.sh "$PWD/build/installed/sigil" \
    build/paired-linker 2 \
    tests/e2e/test_cli_sigil.py::test_link_flags_link_a_library \
    tests/e2e/test_cli_sigil.py::test_missing_library_is_a_link_error
```

The command checks local file consistency against the installed manifest.
Verify the archive against the trusted release digest before installation.
The runner extracts two independent copies of the commit from `BUILD-INFO`,
then uses the same interpreter, worker count and test selection for each.
It records separate logs, JUnit XML, wall and CPU seconds, and peak RSS in
KiB for each run. GNU time reports the maximum resident set observed for
a process in the timed command, not the sum across concurrent workers.

Inspect `cases.csv` by pytest node ID. The command columns record observed
subprocess launch attempts from the test process, without source text or
arguments. A blank column provides no evidence of a direct compiler launch.
A test may use a shared fixture, a persistent reference compiler, or a Python
API. A native launch alone does not establish that an executable was linked.
Inspect the assertions for successful builds and expected errors. Skips,
expected failures and differences remain visible. A failed pytest run, a
different result or selection, or a comparison without a native launch
returns a nonzero status.

Use the full selection only for the final comparison. A small selection
can include startup and runtime preparation costs that dominate the measured
time. Do not extrapolate its timings to the full suite.
