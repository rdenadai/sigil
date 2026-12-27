# Paired benchmark runner in Sigil

The runner compares one workload with two compiler executables, validates a known output on every run and emits paired CPU, wall time and peak RSS samples as CSV. It uses GNU time on Linux, alternates order and discards the first pair as warm-up. Use `run` to time generated programs, `build-cold` to time builds in fresh directories or `build-warm` to time builds that reuse their object caches. Choose a workload long enough for GNU time's centisecond resolution.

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
