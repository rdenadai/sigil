# Collections and virtual calls

Run from the candidate checkout on Linux with LLVM 20 on PATH and a
second checkout of the baseline. Both checkouts need their build dependencies.

```sh
python3 tests/benchmarks/collections/measure.py /path/to/baseline --rounds 10
```

Each compiler builds the same source with its own runtime, once with the
default flags and once with `--optimize`. The runner verifies each LLVM
module, warms up each binary once per case and alternates execution order.
It checks output against expected values on every run. Times are medians
of user plus system CPU time for the entire native process, including
startup and cleanup. Negative changes mean less CPU time.

- Append 12 million bytes or 4 million integers and check length and last value.
- Insert 300,000 distinct integer keys with a string value. Count calls to
  malloc, calloc and realloc during insertion using GNU linker wrapping.
  The count includes table growth. It excludes the initial empty map.
- Visit 1,024 two-integer records 12,000 times and sum both fields.
- Invoke a method 20 million times through the same base parameter with
  single and multiple inheritance. Distinct results check the override.

The cases compare the whole change. They do not isolate individual
instructions or predict application throughput. Repeat on an idle system
before interpreting small differences.
