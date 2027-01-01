# Bulk construction of PriorityQueue

Run on Linux with GNU time. From the checkout with the change, set
`before` to a clean checkout of the base revision. Use the same Python
environment and LLVM tools for both builds. To compare LLVM versions,
repeat the block with each toolchain first on PATH.

```sh
before=../main
bench="$PWD/tests/benchmarks/priority_queue"
scratch=$(mktemp -d)
python -c 'import llvmlite; print(llvmlite.__version__)'
opt --version
llc --version | head -1
(cd "$before" && python -m src.main "$bench/queue.sl" --optimize --build-dir "$scratch/base")
python -m src.main "$bench/queue.sl" --optimize --build-dir "$scratch/head"
taskset -c 1 python "$bench/measure.py" "$scratch/base/queue" "$scratch/head/queue" --pairs 10
```

Choose an available CPU for taskset. Each invocation creates its input
from runtime arguments and checks the first item, length before and after
pops, and a checksum of the popped values against Python's sorted order.
The driver checks empty and singleton queues, then warms both binaries once
per case and shuffles each measured pair with a fixed seed. Reported CPU
and wall times are medians including process launch, GNU time, generation
and output. The Python model runs outside the measured interval. The RSS
column measures the native process. The speedup is the median of the
before/after CPU ratios of the pairs.

The 300,000-item cases pop only eight items to emphasize construction.
The smaller inputs drain the queue to expose costs in pop. Startup often
dominates at 256 items. No timing threshold runs in CI.

For a separate comparison count, instrument a scratch copy of each
checkout. Give Ranked a `comparisons: int64 = 0` field, increment it on
entry to `precedes`, and print it at the start of Ranked.first. Rebuild
and run `queue 100000 reverse 0 71293`. The second line counts heap
comparisons during construction. A custom key with a counting compare
would select the incremental path and measure a different algorithm.
