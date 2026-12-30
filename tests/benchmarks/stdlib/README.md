# Stdlib workloads

Opt-in workloads for JSON, CSV, TOML, regular expressions, URLs, dates, composed string work and the steps of an
HTTP JSON answer. They compare Sigil with Sigil. No CI job fails because of a time.

```sh
uv run python tests/benchmarks/stdlib/measure.py --flag=--optimize --output new.json
uv run python tests/benchmarks/stdlib/measure.py text_ response_ --flag=--optimize --old-compiler ../main
```

The words choose the cases whose names start with them. `--old-compiler` is another checkout: it builds the programs
of this one, the two sides take turns, and the verdict of their CPU times is the one of [`run.py`](../README.md). LLVM
is the one on `PATH`; to compare two versions, run once with each and keep both files.

## What a case is

Each case is one operation that a program repeats `count` times over a few constant inputs:

| Program | Cases | Inputs |
|---|---|---|
| `documents.sl` | `json_`, `csv_`, `toml_` with `parse`, `dump` and `malformed`; `json_record` | 2 to 6 documents |
| `values.sl` | `regex_` compile, find, replace, split, malformed; `url_` parse, write, join, codec, malformed; `date_` parse, format, math, malformed | 3 to 5 texts |
| `text.sl` | `text_<operation>_<data>`: trim, split, lower, upper, replace, join, pipeline; also `template`, `template_pipeline` and `pipeline_records` | 4 lines of `ascii`, `unicode`, `unchanged`, `empty` or `nul`; 2 of `long` |
| `response.sl` | `response_<step>_<payload>`: `to_json`, `dump`, `encode`, `write` (a prototype byte writer), `respond`, `respond_ready` (a `Json`), `respond_headers`, `assemble` | `small` is 1 record, `large` is 100 |

The pipeline of a line is `trim`, `split(',')`, and for each piece `lower` and `replace('a', 'xy')`, then `join('|')`.
`template_pipeline` makes its line with a template first, and `pipeline_records` gets the same lines already made.
`assemble` is `http.bytes` with a header over bytes that exist: the response without any JSON work.

The time of `http` answers over a connection is in [`keepalive/`](../keepalive/README.md). File I/O is in
[`file_text/`](../file_text/README.md).

## Checks

After each run the program prints what it made of each input, once, and the sum of one value of each operation. The
Python module next to each program says what that is, with `json`, `csv`, `tomllib`, `re`, `urllib.parse`, `datetime`
and the string methods. The lines and columns of malformed documents are written down by hand, because Python finds
them in other places. The runner compares the whole output, and `tests/e2e/test_stdlib_benchmarks.py` does it at small
counts in both build modes.

## Numbers

- `start ms` is the CPU time of a run with a count of 0: the process, the inputs and the printed check.
- `ns/op` is the run without that start, divided by the count.
- `allocs/op` and `B/op` are the calls to `malloc`, `calloc` and `realloc`, and the bytes that they ask for, without
  those of a run with a count of 0. `count.c` counts them with `LD_PRELOAD`, on Linux, outside the timed runs. They do
  not depend on the load of the machine.

Every case gets one untimed warm-up, then `--pairs` samples. The JSON file has each sample with its CPU time, wall
time and peak memory, the counts, the commit, the flags and the tools.

## First run

`faa09d0ef`, `--optimize`, llvmlite 20.1.8 with `opt` and `llc` 21.1.8, i7-8750H, 10 samples of each case. Other
programs ran, at a load of 9 to 24, so the times are a first look: compare only two sides of one paired run. The
allocations do not depend on the load. All cases stayed under the 20 MiB floor of the runner.

| Case | ns/op | allocs/op | B/op |
|---|---:|---:|---:|
| `json_parse` | 5,826 | 25.00 | 2083.00 |
| `json_dump` | 8,130 | 54.00 | 3616.00 |
| `csv_parse` | 6,113 | 46.00 | 3829.50 |
| `csv_dump` | 8,002 | 35.50 | 2325.50 |
| `toml_parse` | 14,036 | 74.50 | 6540.00 |
| `toml_dump` | 10,992 | 86.50 | 4919.00 |
| `regex_find` | 4,707 | 17.00 | 4130.67 |
| `regex_replace` | 4,464 | 15.00 | 3946.67 |
| `url_parse` | 5,286 | 40.67 | 3551.68 |
| `url_join` | 12,457 | 120.67 | 8769.00 |
| `date_parse` | 3,658 | 22.00 | 1651.00 |
| `date_format` | 8,160 | 77.50 | 2938.75 |
| `text_template` | 448 | 5.00 | 180.00 |
| `text_template_pipeline` | 1,777 | 17.00 | 880.00 |
| `text_pipeline_records` | 1,525 | 12.00 | 700.00 |
| `text_pipeline_ascii` | 1,736 | 14.50 | 762.25 |
| `text_pipeline_unicode` | 2,398 | 17.00 | 828.50 |
| `text_pipeline_unchanged` | 1,581 | 12.00 | 675.00 |
| `text_split_ascii` | 556 | 5.00 | 303.75 |
| `text_split_long` | 27,192 | 169.00 | 11760.00 |
| `response_to_json_small` | 949 | 6.00 | 736.00 |
| `response_dump_small` | 3,897 | 32.00 | 1822.00 |
| `response_encode_small` | 158 | 2.00 | 183.00 |
| `response_assemble_small` | 3,783 | 36.00 | 4040.00 |
| `response_respond_small` | 8,784 | 74.00 | 6765.00 |
| `response_to_json_large` | 106,130 | 407.00 | 56584.00 |
| `response_dump_large` | 398,443 | 2703.00 | 174433.00 |
| `response_encode_large` | 333 | 2.00 | 4967.00 |
| `response_respond_large` | 548,424 | 3146.00 | 240008.00 |

## Where the text pipeline spends its time

`perf` and `valgrind` were not available. A 1 ms `SIGPROF` sampler over an `--optimize` build of `text.sl` gave these
shares of the samples. They name the next thing to measure, and are no exact profile.

| Functions | `pipeline ascii` | `pipeline unicode` | `split long` |
|---|---:|---:|---:|
| `malloc`, `calloc`, `free`, and the allocator's heap growth | 19% | 17% | 37% |
| list append | 7% | 6% | 11% |
| string retain, release, new | 10% | 7% | 13% |
| find, replace, join | 16% | 10% | 4% |
| case mapping and UTF-8 decoding | 8% | 25% | 8% |
| unexported libc code, which the sampler cannot name | 15% | 11% | 13% |

Nothing points to the cost of a call into the runtime as such.
