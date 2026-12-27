# Checked integer reductions

Which loops can LLVM vectorize while preserving Sigil's first failing addition? Run this comparison explicitly from
the repository root with the usual native toolchain, Python environment and Z3 on `PATH`.

```sh
uv run python tests/benchmarks/reductions/measure.py --output reductions.json
uv run python tests/benchmarks/reductions/measure.py --compiler ../another-checkout --output other.json
```

Use `--rounds 10 --repeats 1` for a smoke test. No timing threshold or solver runs in CI for this benchmark.
The compiler checkout supplies `src`. Both commands use the same source and Python interpreter from here.

## What changes

| Mode | Source | Flags |
|---|---|---|
| plain | Blank only the two loop invariants, keep the length contracts and checked arithmetic | `--optimize` |
| checked | `reductions.sl`, including the runtime cost of invariants | `--optimize` |
| proof | Identical to checked | `--optimize --verify=remove` |

Compare proof with checked to isolate the flag. Compare it with plain to judge the benefit of adding those invariants and
paying for proofs. An invariant runs on every iteration unless proven and removed.

All four kernels have the same valid length range, 0 through 4,096. They intentionally share one binary. The driver
receives the kernel, number of rounds and seed at runtime. It fills the arrays once and changes one input between
rounds. Each timed invocation includes setup and the checksum. A Python model checks every result.

- `count` can increment at most once per element. The upper bound on the count suffices to prove the addition safe.
- `bounded` widens signed 32-bit inputs to 64 bits. After `i` steps the sum lies between `i * INT32_MIN` and
  `i * INT32_MAX`. Both products fit, even at the largest allowed length.
- `unrestricted` accepts any signed 64-bit inputs. It must check every addition.
- `prefix` also writes each running sum to an output array. This recurrence has observable effects. Replacing it with an
  unordered reduction would lose the writes.

Before timing, a zero round count selects explicit inputs from the remaining arguments. The runner checks empty arrays,
integer limits, the threshold at 500, full arrays of both 32-bit extrema and overflowing intermediate sums. For example,
`prefix 0 0 9223372036854775807 1 -1` must print the first two writes and stop at the third addition, even though the
mathematical final sum fits. The runner checks the error and source location. It repeats the controls with a simulated
solver timeout for every query and requires exactly the checked build's pre-optimization IR.

## How to read the report

Each round builds all three modes in fresh directories with a warm C runtime cache. The three executions of each
kernel are adjacent. A seeded shuffle changes both triplet order and mode order. JSON retains all paired samples in
round order, compiler metadata, verifier messages and machine load. CPU and wall time include child processes.
`build.py` wraps the solver queries in that compiler process and records their cost separately, including startup
of Z3 for each query. Compile cost covers the whole program once per mode.

Peak RSS uses the shared benchmark runner. When GNU time is available at `/usr/bin/time`, execution uses its child
peak to avoid the Python runner's memory floor. Its launch is included in execution time. Otherwise peaks near the
runner's floor are upper bounds.

The runner counts calls to overflow and vector reduction intrinsics in the actual IR before and after optimization.
To attribute LLVM remarks to loops after inlining, it also replays `opt -O3` outside the measurements. A diagnostic copy
inlines the mandatory array access helpers before LLVM's `debugify` labels instructions. The report marks a mismatch if
the set of remarks including multiplicities or the optimized intrinsic counts differ from the original, or a kernel
lacks locations. In that case inspect the raw remarks before drawing conclusions. The timing always uses the original
compiler output.

## Measurements for #683

Linux x86-64, Intel i7-8750H, Python 3.13.13, LLVM 21.1.8, Z3 4.13.3. Each run used `taskset -c 2` before the commands
above with 30,000 rounds, seed 42 and ten samples per mode. Other work shared this machine. The median load averages
were 7.14 and 10.57. Compare modes within a checkout. The two checkout runs were sequential.

Each cell gives median CPU ms / wall ms / peak MiB. The last column is the median of paired CPU ratios
(plain divided by proof), so a number above 1 favors proof.

| Compiler | Phase | Plain | Checked | Proof | Plain / proof |
|---|---|---|---|---|---|
| `15bba0d6` | compile | 938.6 / 945.3 / 105.0 | 799.0 / 805.7 / 105.1 | 3801.2 / 3822.3 / 105.8 | — |
| | count | 431.6 / 431.8 / 1.9 | 1417.0 / 1417.6 / 1.9 | 41.0 / 41.1 / 1.9 | 9.67 |
| | bounded | 70.1 / 70.3 / 1.9 | 1442.9 / 1444.1 / 1.9 | 57.5 / 57.6 / 1.9 | 1.23 |
| | unrestricted | 93.4 / 93.6 / 1.9 | 61.7 / 61.9 / 1.9 | 65.2 / 65.4 / 1.9 | 1.45 |
| | prefix | 331.8 / 332.0 / 1.9 | 265.7 / 265.9 / 1.9 | 317.3 / 317.6 / 1.9 | 1.01 |
| `40f28d5c` | compile | 1058.9 / 1066.4 / 105.0 | 1024.0 / 1030.9 / 105.1 | 4404.9 / 4441.0 / 105.9 | — |
| | count | 462.4 / 462.6 / 1.9 | 1613.7 / 1614.4 / 1.9 | 50.2 / 50.5 / 1.9 | 9.52 |
| | bounded | 84.3 / 84.6 / 1.9 | 1650.7 / 1651.4 / 1.9 | 41.8 / 42.1 / 1.9 | 2.05 |
| | unrestricted | 109.1 / 109.3 / 1.9 | 113.4 / 113.7 / 1.9 | 70.1 / 70.4 / 1.9 | 1.52 |
| | prefix | 398.4 / 398.8 / 1.9 | 248.3 / 248.6 / 1.9 | 305.9 / 306.3 / 1.9 | 1.32 |

Only the proof build selected functions. In both checkouts it selected all four kernels and `main`, verified `count` and
`bounded`, left `unrestricted` unproven and skipped `prefix` (writes to an externally held array) and `main`
(command-line arguments). The verifier removed nine checks across the program after twelve solver calls.
The median CPU and wall cost of those calls was 2862 / 2881 ms at `15bba0d6` and 3381 / 3412 ms at `40f28d5c` (#679).

| Loop | Optimized `sadd.with.overflow.i64` calls, plain / checked / proof | First obstacle and outcome |
|---|---|---|
| count | 1 / 0 / 0 | An early exit prevents reduction recognition. The checked invariant still has an exit. Proof vectorizes, width 2, interleave 2. |
| bounded | 1 / 0 / 0 | LLVM reports a potentially faulting early exit in plain. The checked invariant also has an exit. Proof vectorizes, width 2, interleave 2. |
| unrestricted | 1 / 1 / 1 | A potentially faulting early exit remains in all modes. |
| prefix | 2 / 2 / 2 | The running value escapes each iteration. LLVM reports multiple exits and array bounds, with separate tracing and non-tracing paths. |

Proof beat both plain and checked on count and bounded in all ten CPU pairs on both checkouts. The speedup over
checked alone (34.05× and 26.05× on main) includes eliminating per-iteration contract execution. It overstates the gain
over ordinary code. On both checkouts proof was slower than checked on prefix in all ten pairs.

The optimized totals include one additional checked 64-bit addition for the driver checksum in each mode.
The range change in #679 drops the program from two to one checked 32-bit addition in each optimized mode.
LLVM already folds the two provably safe overflow intrinsics when the invariants run. Those scalar contract checks
are expensive. Removing them by proof exposes two `llvm.vector.reduce.add.v2i64` calls. Neither negative control
vectorized. Timing changes there, including slower cases, cannot be credited to vectorization.

**Recommendation.** Use proofs selectively for frequently executed, bounded reductions. The conditional count makes
a stronger case here than the widened sum. Keep the normal checked path for arbitrary sums and scans. Budget for the
proof on every rebuild. Removal deliberately bypasses saved solver answers in [proofs.py](../../../src/cli/proofs.py)
and the object cache in [main.py](../../../src/main.py). This benchmark gives no reason to change either safety rule
or to enable a solver by default.
