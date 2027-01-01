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
before=/absolute/path/to/checkout-at-5da31351
cc --version
bash "$bench/build.sh" "$out"
taskset -c 4 uv run python "$bench/measure.py" "$out" --size 300000 --pairs 10 > "$out/loops.jsonl"
for v in 20 21; do (
    export PATH="/usr/lib/llvm-$v/bin:$PATH"
    opt --version
    llc --version | head -1
    taskset -c 3 uv run python "$bench/word.py" --before "$before" --size 300000 --pairs 48 > "$out/word$v.jsonl"
); done
```

Each case has one warm-up per variant followed by shuffled pairs. The
reported speedup is the median of paired CPU ratios. In loops.jsonl the
first series is get/set and the second uses one lookup on hits. Each process
draws a fresh hash secret. Compare distributions, since equal inputs do
not guarantee equal probe sequences.

## What runs

- **Prebuilt words.** The C probe uses the word_count generator and
  precomputes the sequence of string handles. It times only the update
  loop including growth and any requested removals. The control calls
  the public C get and set. The candidate calls the runtime helper sigil_map_increment_i64.
  Changes in map length count misses for both variants. Both paths check overflow before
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
- **End to end.** word.py compiles the same word_count.sl and histogram.sl
  in each checkout with `--optimize`. Every sample checks the existing
  Python model. Timings include launch, formatting, grouping, sorting
  and output. The histogram uses integer keys and must stay on the
  ordinary get/set path.

## Production implementation

The compiler recognizes a local map[string, int64] and a string key
when both occurrences of each resolve to the same binding and the
default and step are the integer literals zero and one. It falls back
for different bindings, other element types and computed arguments.
A hit increments the plain value and advances the mutation version.
A miss takes the usual set path, including its second lookup. The
helper checks overflow before mutation eligibility. An overflow
reports the source position of the addition. No slot is
held across a user callback. This does not change the map layout.

### Runtime probe

At 300,000 updates, ten pairs on a shared i7-8750H with GCC 15.2.
Times are median milliseconds. The ratio is the median across pairs.

| Workload | CPU get/set → single | Wall get/set → single | Paired speedup |
| --- | --- | --- | --- |
| 5,000 reused words | 31.42 → 18.49 | 31.42 → 18.50 | 1.71× |
| Equal strings from two pools | 35.45 → 20.62 | 35.45 → 20.62 | 1.71× |
| Same with 96-byte prefix | 50.07 → 29.53 | 50.08 → 29.53 | 1.70× |
| 2,900 keys / 8,192 slots | 28.49 → 15.96 | 28.50 → 15.97 | 1.78× |
| 5,700 keys / 8,192 slots | 38.35 → 22.69 | 38.36 → 22.69 | 1.68× |
| Remove every third update | 65.14 → 52.76 | 65.14 → 52.76 | 1.22× |
| Growth | 123.15 → 113.98 | 123.18 → 113.99 | 1.09× |

With 5,000 reused words the probe counted 605,724 → 310,724 hashes
and 1,057,964 → 534,627 occupied probes. Each run used 5,035
allocations and 196,920 retained table bytes. Peak RSS was 19,064
KiB in both. A stored hash was not evaluated. This change removes
a lookup without extra per-entry memory.

### Full programs

48 pairs per workload and toolchain at 300,000 updates against 5da31351
with llvmlite 0.45.1. Times are median milliseconds. The peak includes
launcher overhead and matched across both builds in each row.

| LLVM | Program | CPU before → after | Wall before → after | Peak KiB | Paired speedup |
| --- | --- | --- | --- | --- | --- |
| 20.1.8 | word_count | 52.11 → 38.47 | 52.21 → 38.58 | 17284 | 1.36× |
| 21.1.8 | word_count | 52.20 → 38.56 | 52.30 → 38.66 | 17308 | 1.36× |
| 20.1.8 | histogram | 38.75 → 39.09 | 38.85 → 39.24 | 17284 | 0.99× |
| 21.1.8 | histogram | 39.54 → 39.76 | 39.65 → 39.89 | 17308 | 0.99× |

An earlier candidate shared both the generic insertion and replacement
helpers. GCC changed how it inlined them in ordinary maps and histogram
lost 3–5% on this host even with identical Sigil object files. Checking
only hits and delegating misses to set restored byte-identical histogram
executables versus the baseline on both toolchains. The small remaining
variation in this control measures run-to-run noise.
