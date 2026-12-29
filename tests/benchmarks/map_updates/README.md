# String map updates (#685)

How much does the second lookup cost in
`counts.set(word, counts.get(word, 0) + 1)`? These opt-in Linux probes use
the current runtime. Neither changes the compiler, its cache or its API.

## Reproduce

Run at the repository root on Linux x86-64 with GCC, GNU ld, ASan and
UBSan. Choose an available CPU. Select each LLVM installation on PATH
before running word.py. The C probe only needs to run once.

```sh
set -eu
bench=tests/benchmarks/map_updates
out=$(mktemp -d)
cc --version
bash "$bench/build.sh" "$out"
taskset -c 4 uv run python "$bench/measure.py" "$out" --size 300000 --pairs 10 > "$out/loops.jsonl"
for v in 20 21; do (
    export PATH="/usr/lib/llvm-$v/bin:$PATH"
    opt --version
    llc --version | head -1
    taskset -c 3 uv run python "$bench/word.py" --size 300000 --pairs 10 > "$out/word$v.json"
); done
```

Each case has one warm-up per variant and ten shuffled pairs. The
reported speedup is the median of paired CPU ratios. In loops.jsonl the
first series is get/set and the second uses one lookup. Each process
draws a fresh hash secret. Compare distributions, since equal inputs do
not guarantee equal probe sequences.

## What runs

- **Prebuilt words.** The C probe uses the word_count generator and
  precomputes the sequence of string handles. It times only the update
  loop including growth and any requested removals. The control calls
  the public C get and set. The candidate includes maps.c to reuse its
  private lookup, add and replace. Both paths check overflow before
  writing, including in a separate INT64_MAX check. The driver compares
  every final entry, insertion order, missed updates and mutation
  version to Python. It releases the input handles before iteration.
- **Instrumentation.** A separate run counts seeded hash callbacks
  (including rehashes), occupied lookup probes via key equality, and
  malloc/calloc/realloc calls from the linked objects during the loop.
  Empty slots and index maintenance without equality are excluded from
  the probe count. Retained table bytes cover the map, allocated key
  and value arrays, index and hole marks, excluding the strings and
  allocator overhead. Peak RSS covers the whole process including
  setup and may include the Python launcher's high water mark.
- **Sanitizers.** Both variants run on empty, singleton and representative
  inputs. The 31-key case substitutes a constant hash mapping to the last
  slot through capacity 64, forcing wraparound, equality on collisions,
  growth, removals and reinsertion. It checks refusal diagnostics and
  unchanged state for held and frozen maps. This test hash is confined
  to the probe.
- **End to end.** word.py compiles the existing word_count.sl at
  `--optimize`. It checks the source digest and the exact IR calls,
  then sends a specialized copy to llc through stdin. Only the count
  update changes. The private call returns the old value and the write
  status. Its guard prevents writing on overflow and the generated
  overflow and allocation error branches remain. Both objects link
  against the same runtime. Every sample checks the existing Python
  word_count model. Timings include launch, formatting, grouping,
  sorting and output. Review the specialization if the source or IR
  changes.

## Sample at 078afecb

Shared i7-8750H, GCC 15.2, llvmlite 0.45.1, 300,000 updates. Times are
medians in milliseconds. Other builds ran on this host, so wall times
in particular are noisy.

| Workload | CPU get/set → single | Wall get/set → single | Paired speedup |
| --- | --- | --- | --- |
| 5,000 reused words | 94.23 → 60.13 | 145.01 → 103.99 | 1.60× |
| Equal strings from two pools | 119.21 → 77.81 | 180.59 → 133.56 | 1.52× |
| Same with 96-byte prefix | 179.15 → 125.31 | 299.42 → 241.48 | 1.44× |
| 2,900 keys / 8,192 slots | 90.41 → 56.54 | 159.51 → 113.01 | 1.64× |
| 5,700 keys / 8,192 slots | 136.72 → 90.62 | 257.88 → 163.82 | 1.54× |
| Remove before every third update | 210.12 → 152.71 | 326.19 → 253.95 | 1.32× |
| Growth, 189,519 misses | 319.14 → 263.39 | 625.54 → 547.54 | 1.16× |
| Full word_count LLVM 20.1.8 | 175.08 → 133.28 | 271.62 → 201.55 | 1.31× |
| Full word_count LLVM 21.1.8 | 185.06 → 142.73 | 316.02 → 193.15 | 1.31× |

For 5,000 reused words the counts were 605,724 → 305,724 hashes,
1,078,824 → 502,308 occupied probes, 5,035 allocations and 196,920
retained table bytes in both versions. Peak RSS medians matched within
each pair of series, 18,832 KiB for this loop and 31.11/31.18 MiB for
the full runs on LLVM 20/21 respectively.

## Decision

Investigate a narrowly proven compiler specialization. No slot may survive
a user callback or any operation that could move entries. These programs
only use local maps, built-in strings, plain int64 counts and a constant
increment. General expressions, overloaded equality, mutable aliases,
different defaults and callbacks require independent proofs or the
original path. Test those fallback paths and ordinary map performance
before shipping. The benchmark itself has no production dispatch.

The measurements show redundant work but do not isolate unequal
comparisons as the dominant cost. A fingerprint could only skip unequal
comparisons and would still need equality on a match. A stored uint64
per entry would add 65,536 bytes at capacity 8,192, plus maintenance on
compaction and resize. No stored-hash variant was measured here.
