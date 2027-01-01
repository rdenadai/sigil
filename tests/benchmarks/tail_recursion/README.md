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

## Recorded comparison

Linux x86-64, LLVM 20.1.8, 2026-12-29. Compare the same workload on
`27dcc5ab3` (parent) and `6e09960e4` (this change). Each successful row
shows ten measured runs at 10,000,000 steps. The checksum was 258997447.
The machine was shared with other builds. The large timing ranges make
this run unsuitable for claiming a speedup.

| Revision | Build | Variant | Median ms | Min–max ms | Max RSS KiB |
| --- | --- | --- | ---: | ---: | ---: |
| current | normal | loop | 368.7 | 202.8–661.1 | 2400 |
| current | normal | tail | 248.1 | 157.2–419.1 | 2408 |
| current | normal | checked | 2,491.4 | 1,164.9–2,922.5 | 2432 |
| current | optimized | loop | 189.2 | 151.2–312.2 | 2528 |
| current | optimized | tail | 195.1 | 40.5–274.4 | 2504 |
| current | optimized | checked | 441.2 | 174.9–624.6 | 2424 |
| before | normal | loop | 314.5 | 66.6–523.1 | 2536 |
| before | normal | tail | stack overflow | — | — |
| before | normal | checked | stack overflow | — | — |
| before | optimized | loop | 175.8 | 76.1–324.8 | 2528 |
| before | optimized | tail | 181.4 | 64.8–248.8 | 2392 |
| before | optimized | checked | 431.3 | 170.9–646.0 | 2392 |

At 1,000 steps the parent's normal build moved the probe by 32,000 bytes
for plain recursion and 176,000 bytes with contracts. Both versions of
the current binary recorded zero displacement at every depth, including
10,000,001 probe samples using a 512 KiB stack. The measured section
made zero wrapped allocations in each successful run.

| Revision and build | Build wall time (s) | Executable bytes |
| --- | ---: | ---: |
| current-normal | 3.27 | 40,416 |
| current-optimized | 2.45 | 34,536 |
| before-normal | 2.34 | 40,336 |
| before-optimized | 3.24 | 34,536 |
