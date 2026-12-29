# Tail recursion

Run on Linux with the Sigil toolchain, GNU time, util-linux and glibc.
For a comparison pass the path to a second checkout with its dependencies
installed. Omit the baseline to check only the current compiler.

```sh
uv run python tests/benchmarks/tail_recursion/measure.py --baseline ../main > tail.json
```

Each compiler builds the same program in normal and optimized modes.
The runner verifies the IR, records compilation wall time and executable
size, then checks each result against a Python integer model. The program
receives the depth and variant at runtime. It computes a recurrence
modulo 2³¹ from seed 7. The timing includes the variant dispatch and
excludes argument parsing, printing and process startup.

- Compare a source loop, a direct self return and a self return with
  `requires` and `decreases`. Use 1, 1,000, 100,000 and 10,000,000 steps.
- Measure each variant in a fresh process with an 8 MiB stack. Discard one
  warm-up and shuffle ten repetitions with a fixed seed. JSON includes
  every elapsed time in nanoseconds, min/median/max, per-process peak
  RSS in KiB and the count of wrapped malloc/calloc/realloc calls during
  the traversal. A baseline stack overflow is reported separately.
- In a separate process with a 512 KiB stack, call the same non-inlined
  C probe once on entry and after every step. Compare every address of
  its local byte with the first one. Check the sample count, zero
  displacement and zero allocations on the current build. This measures
  frame accumulation at one site. Transient helper frames can still use
  stack between samples. See also the [IR tests](../../codegen/test_tail_recursion.py).

The link uses the existing [allocation counter](../persistent_versions/allocations.c).
Run on a quiet host for timing comparisons. Shared CPU time, runtime caches
and process startup affect the results. No speed ratio is a correctness gate.
