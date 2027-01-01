# Stable string sorting and binary search (#698)

This opt-in workload separates input generation, ascending list sort,
a lower bound search written in Sigil and the built-in `list.search`.
Both searches return the first matching index, using -1 for a miss.
They process the same sequence of keys, alternating existing references
with absent keys that have an extra suffix, plus two boundary misses.

## Reproduce

Use Linux x86-64, GCC, GNU ld, GNU time, gprof and a synced Python
environment. From the repository root, adjust the LLVM paths and choose
a CPU available to the process. Each build uses the same Sigil source.

```sh
set -eu
export PATH="$PWD/.venv/bin:$PATH"
bench=tests/benchmarks/string_sort
out=$(mktemp -d)
for v in 20 21; do (
    export PATH="/usr/lib/llvm-$v/bin:$PATH"
    opt --version
    llc --version | head -1
    bash "$bench/build.sh" "$out/$v"
); done
taskset -c 4 python "$bench/measure.py" "$out/20" "$out/21" \
    --size 100000 --seed 698 --pairs 7 > "$out/samples.jsonl"
sha256sum "$out"/*/timed/strings.o
for v in 20 21; do (
    cd "$out/$v/profile"
    ./strings 500000 698 random >/dev/null
    gprof ./strings gmon.out > flat.txt
); done
```

Python generates the same ten-digit keys, sorts them independently and
uses bisect_left for the expected checksum. It checks every sorted value
and both checksums. A separate descending keyed sort verifies the original
order within each length group. Every shape includes empty and singleton
controls. After one warm-up per build, the driver shuffles the order
within each measured pair. The JSON lines include all phase times in
nanoseconds and whole-process peak RSS in KiB. Clock readings exclude
printing the results and validation. The manual loop runs first, so
cache effects can influence the second loop.

A separate executable counts calls with GNU ld wrappers. Allocations
include malloc, calloc, realloc and aligned_alloc calls from linked
objects. Calls internal to a translation unit or shared library can
bypass wrappers. String ordering and equality have separate counters.
The timed build has no wrappers. The profile build adds -pg at link time
for flat sampling only, so it does not provide a call graph.

## Sample at 5da31351

Linux x86-64, i7-8750H, GCC 15.2, llvmlite 0.45.1, LLVM 20.1.8 and
21.1.8 with optimization enabled. Seven paired trials, seed 698 and
100,000 keys. Each phase shows median CPU / wall milliseconds.
Other builds ran on the same host. The two timed Sigil objects had
identical SHA-256 digests, so these timings do not establish an LLVM
version advantage.

| Shape | LLVM | Generate | Sort | Manual | Built-in | Peak KiB |
| --- | --- | --- | --- | --- | --- | --- |
| sorted | 20 | 45.71/45.71 | 2.15/2.15 | 83.24/83.24 | 38.61/38.61 | 15604 |
| sorted | 21 | 48.91/48.89 | 2.06/2.05 | 87.5/87.5 | 38.86/38.85 | 15608 |
| reverse | 20 | 44.24/44.24 | 40.65/40.65 | 81.14/82.17 | 37.02/37.16 | 16276 |
| reverse | 21 | 29.54/29.53 | 30.28/30.28 | 80.35/81.17 | 39.15/39.15 | 16248 |
| duplicates | 20 | 50.34/105.73 | 106.01/229.53 | 92.85/201.74 | 42.54/93.97 | 16248 |
| duplicates | 21 | 50.57/101.6 | 106.71/150.17 | 81.07/147.98 | 41.18/78.16 | 16280 |
| random | 20 | 46.28/46.79 | 120.96/121.13 | 191.76/191.76 | 134.42/135.56 | 16248 |
| random | 21 | 45.88/46.09 | 102.99/103.25 | 148.6/148.61 | 89.16/89.16 | 16296 |
| unicode | 20 | 50.8/51.13 | 133.03/133.03 | 203.69/203.89 | 137.71/137.71 | 21012 |
| unicode | 21 | 51.2/51.53 | 132.0/132.0 | 183.05/184.2 | 125.26/125.26 | 21012 |

Counts matched across both versions. On the random input the sort
performed 1,566,533 string comparisons and allocated once. For sorted
input those numbers fell to 99,999 and zero. Generation took 400,032
allocation calls on random input. Neither search allocated. The manual
search made 1,669,027 ordering and 100,001 equality calls. Built-in
search made 1,769,028 ordering calls. The larger difference was in
string retains, 3,638,059 for manual versus 100,002 for built-in.

With 500,000 random keys, gprof attributed about 35% of sampled
executable time to sigil_string_retain and 31–34% to
sigil_string_byte_length. This includes all phases and output, and
excludes samples inside shared libraries. The counts suggest looking
at temporary ownership around list reads before changing the sort.
Use the existing list.search for this first-match workload. A compiler
optimization would need to prove that no mutation can invalidate a
borrowed value and preserve error order. No runtime behavior changes
in this experiment.
