# Quartiles in stats.describe

Run both builds with the same Python environment and LLVM tools. Set
`before` to a clean baseline checkout. The runner uses GNU time for the
child's peak RSS on Linux. Choose an available CPU for taskset.

```sh
before=/path/to/baseline
bench="$PWD/tests/benchmarks/describe"
out=$(mktemp -d)
python -c 'import llvmlite; print(llvmlite.__version__)'
opt --version
llc --version | head -1
(cd "$before" && python -m src.main "$bench/describe.sl" --optimize --build-dir "$out/before")
python -m src.main "$bench/describe.sl" --optimize --build-dir "$out/after"
taskset -c 1 python "$bench/measure.py" "$out/before/describe" "$out/after/describe"
grep -E 'call .*sigil_matrix_(sort|quantile)' "$out/after/describe_opt.ll"
```

The runner compares special-value and multidimensional controls and the
empty-input error across builds. It checks every field of finite summaries
against Python, then requires byte-identical output in the other runs.
It runs 30 summaries for 4096 values and three for 180000, changing the
first value after each summary. Generation, startup, output and the timing
wrapper contribute to measured times. The Python model runs separately.

Each shape gets a warm-up of both builds and ten pairs in seeded shuffled
order. Columns give median CPU and wall milliseconds and RSS in KiB for
the baseline and candidate, then the median paired CPU ratio. Timings
are for manual review only. In optimized IR expect one sort and three
sorted quantile reads instead of three independent quantile operations.
