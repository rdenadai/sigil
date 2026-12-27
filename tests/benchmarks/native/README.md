# Paired benchmark runner in Sigil

The runner compiles one workload with two compiler executables, validates a known output on every run and emits paired CPU, wall time and peak RSS samples as CSV. It uses GNU time on Linux, alternates order and discards the first pair as warm-up. It measures execution of the generated programs. Choose a workload long enough for GNU time's centisecond resolution.

From the repository root, with a native compiler and its runtime archive:

```sh
seed=/absolute/path/to/sigil
scratch=$(mktemp -d)
"$seed" build --optimize --build-dir "$scratch/tools" tests/benchmarks/native/compare.sl
"$scratch/tools/compare" "$seed" "$seed" "$PWD/tests/benchmarks/programs/collatz.sl" \
    "$scratch/programs" collatz 1000 '59542 178' 3
```

This small Collatz case checks the workflow; use the existing reference models for the expected checksum of a larger case. The original benchmark suite still covers compiler phases, cold and warm build costs, and more workloads.
