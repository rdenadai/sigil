# Benchmarks

Fifteen Sigil programs and a runner that measures how long they take to compile and to run. They compare Sigil with
Sigil: two commits, or two sets of flags. They say nothing about other languages, and no CI job fails because of a time.

| Program | What it exercises |
|---|---|
| `collatz` | checked integer arithmetic and branches that the processor cannot predict |
| `array_scan` | `get` and `set` by index in an `array`: sum, filter, prefix sum |
| `list_scan` | the same work in a `list` |
| `sort_search` | the `sort` of a list, and a binary search written in Sigil |
| `histogram` | reads and writes of a `map`, with few and with many keys |
| `graph_bfs` | lists in a list, and a list that grows as a queue |
| `graph_bfs_flat` | the same graph and search with flat fixed-degree adjacency |
| `text_parse` | templates, `split`, `trim`, and text read as numbers |
| `text_parse_repeated` | repeatedly split, trim, and convert the same input |
| `text_parse_cached` | parse that input once, then run the same checksum loop |
| `objects` | method calls that write to fields, and an object made in each step |
| `calls` | recursion, and a closure called through a parameter |
| `results` | `Result` with `try` and `match`; two calls in seven fail |
| `matrix_product` | `Matrix` with `get` and `set`, and `matmul` |
| `nbody` | `float64` in small arrays |

Each program takes its size as an argument, so the compiler cannot compute the result, and prints a checksum.
`models.py` has the same work in Python. The runner compares the two before it measures, and after every run.
`tests/e2e/test_benchmarks.py` does it at small sizes.

## Measure

From the root of the repository, on Linux or macOS:

```sh
uv run python benchmarks/run.py --flag=--optimize --output new.json
uv run python benchmarks/run.py collatz nbody --repeats 20
```

Ten samples of everything take about two minutes. In each round the runner compiles and runs every program once, in a
new random order. It records, for each sample:

- the CPU time and the wall time. A compilation includes `opt`, `llc` and the C compiler, but not the C runtime, which
  is built before the first sample.
- the peak memory. The kernel never reports less than the peak of the runner itself, shown as `< 18 MiB`.

The JSON file has every sample, the commit, the flags, the processor, the versions of the tools, and the load of the
machine in each round. It does not have the name of the machine or of the user.

## Compare

To compare two commits, or two sets of flags, measure both in one run:

```sh
uv run python benchmarks/run.py --flag=--optimize --old-compiler ../main
uv run python benchmarks/run.py --flag=--optimize --old-flags ""
```

`--old-compiler` is another checkout, which compiles the programs of this one. `--old-flags` has the other flags, `""`
for none; without it, both sides use `--flag`. Everything that is not given is the same on both sides.

The two sides take turns: the old and the new sample of a program follow each other, in a random order, so both meet
the same machine. Each cell is new / old, the median of the ratios of these pairs, so 0.50 is half the time. It says
`better` or `worse` when nine of ten pairs show the same difference and it is at least 3%, and `noise` otherwise. With
less than ten repeats, chance alone can do that. Two equal builds gave `noise` in every cell at a load of 8.7. With
`--output`, one file has both sides, and `--compare pair.json` shows it again.

When the two sides cannot run together, compare two files:

```sh
uv run python benchmarks/run.py --flag=--optimize --output new.json
uv run python benchmarks/run.py --compare old.json new.json
```

Here `noise` means that the middle halves of the two sets of samples overlap, or that the medians differ by less than
3%. Two files come from two moments, and a laptop that is hot or busy can be three times slower for a minute. The
runner also times a fixed piece of Python in each round, and `--compare` warns when that one or the load changed. Even
so, two files of one build, at loads of 2.8 and 5.6, gave a false `worse` for 4 of 22 times, up to 1.33.

## Versions of a collection

`persistent_versions/` compares a `PersistentVector[int64]` with a `list[int64]` that is cloned for each version to keep:

```sh
uv run python benchmarks/persistent_versions/run.py
uv run python benchmarks/persistent_versions/run.py --size 1000000 --rounds 16 --updates 1 1000 --output versions.json
```

Each round changes some elements, `updates`, spread over the collection. With `one` version nothing else holds the
collection, and with `many` each round first keeps the version before it. The program checks every element of every
version at the end, and the runner checks their sums against a model in Python.

The columns are the time of an update with its share of the copies, the allocations and the memory that a round adds,
and the time of a `get`. `allocations.c` counts, so these two numbers are the same in every run; it needs Linux and
the GNU linker. A vector that is updated in place allocates nothing:

```text
32768 elements, 64 rounds, load 3.2
 updates versions           ns/update  allocs/round  KiB/round  ns/read
       1 one      vector        118.2           0.0        0.0     44.4
       1 one      list            9.5           0.0        0.0      0.9
       1 many     vector       1920.4          22.1        1.8     45.4
       1 many     list       184979.2           2.1      260.1      0.9
      64 one      vector         87.0           0.0        0.0     45.9
      64 one      list            8.6           0.0        0.0      0.9
      64 many     vector        737.4         304.1       42.1     45.3
      64 many     list         2904.7           2.1      260.1      0.9
    1024 one      vector         91.0           0.0        0.0     47.1
    1024 one      list            2.6           0.0        0.0      0.9
    1024 many     vector        453.7        3183.1      454.6     46.2
    1024 many     list          190.3           2.1      260.1      0.9
   32768 one      vector        100.7           0.0        0.0     50.2
   32768 one      list            2.6           0.0        0.0      0.9
   32768 many     vector        115.2        3183.1      454.6     50.4
   32768 many     list            8.6           2.1      260.1      0.9
```

## Example

Times depend on the machine: these show only what the output looks like. A laptop, while other programs ran:

```text
9343c33656a5 --optimize on Intel(R) Core(TM) i7-8750H CPU @ 2.20GHz, load 6.0
                           run CPU    run wall    run peak         compile CPU  compile wall
array_scan          0.456 s +-  4%     0.456 s    < 18 MiB      0.766 s +-  2%       0.766 s
calls               0.451 s +-  2%     0.452 s    < 18 MiB      0.589 s +-  6%       0.589 s
collatz             0.459 s +-  2%     0.460 s    < 18 MiB      0.538 s +-  7%       0.538 s
graph_bfs           0.251 s +- 11%     0.252 s      60 MiB      0.598 s +-  5%       0.598 s
histogram           0.446 s +-  4%     0.447 s    < 18 MiB      0.553 s +-  4%       0.552 s
list_scan           0.439 s +-  5%     0.439 s    < 18 MiB      0.581 s +-  5%       0.581 s
matrix_product      0.216 s +-  5%     0.216 s    < 18 MiB      0.676 s +-  5%       0.676 s
nbody               0.475 s +-  6%     0.475 s    < 18 MiB      0.693 s +-  4%       0.693 s
objects             0.463 s +-  4%     0.463 s    < 18 MiB      0.583 s +-  4%       0.583 s
results             0.185 s +- 28%     0.185 s    < 18 MiB      0.544 s +-  2%       0.544 s
sort_search         0.475 s +-  6%     0.475 s    < 18 MiB      0.593 s +-  7%       0.592 s
text_parse          0.449 s +-  4%     0.450 s      58 MiB      0.571 s +-  8%       0.570 s
```

Without `--optimize` (old, at a load of 3.8) and with it (new, at 6.0):

```text
new / old
                         run CPU        run peak     compile CPU
array_scan           0.62 better     not visible      1.12 worse
calls                0.84 better     not visible      1.34 worse
collatz              0.52 better     not visible      1.29 worse
graph_bfs            0.73 better      1.00 noise      1.21 worse
histogram            0.51 better     not visible      1.20 worse
list_scan            0.58 better     not visible      1.30 worse
matrix_product       0.57 better     not visible      1.23 worse
nbody                0.73 better     not visible      1.18 worse
objects              0.72 better     not visible      1.23 worse
results              0.58 better     not visible      1.24 worse
sort_search          0.70 better     not visible      1.28 worse
text_parse           0.67 better      1.00 noise      1.14 worse
```
