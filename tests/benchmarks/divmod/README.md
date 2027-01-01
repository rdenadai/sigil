# Constant floor division and remainder (#693)

This opt-in benchmark exercises signed values on both sides of zero. The
divisor must be a **literal** in the loop. The count and seed come from the
command line. No heap allocation is needed inside the loop.

Run from the candidate checkout on Linux with GNU time and a Python
environment that supports both compiler revisions. Set `BEFORE` to the
absolute path of a clean baseline checkout. Select the LLVM tools with
`PATH`. Choose a CPU available on the host.

```sh
set -eu
: "${BEFORE:?set BEFORE to a baseline checkout}"
here=$PWD/tests/benchmarks/divmod
scratch=$(mktemp -d)
python -c 'import llvmlite; print(llvmlite.__version__)'
opt --version
llc --version | head -1
for d in 2 8 256; do
    sed "s|// 8|// $d|g;s|% 8|% $d|g" "$here/divmod.sl" > "$scratch/divmod.sl"
    (cd "$BEFORE" && python -m src.main "$scratch/divmod.sl" --optimize --build-dir "$scratch/before$d")
    python -m src.main "$scratch/divmod.sl" --optimize --build-dir "$scratch/after$d"
    taskset -c 2 python "$here/measure.py" "$d" "$scratch/before$d/divmod" "$scratch/after$d/divmod" > "$scratch/$d.json"
done
echo "$scratch"
```

Each JSON file contains 12 shuffled pairs after one warm-up pair.
CPU and wall times include process startup and the GNU time wrapper.
Peak RSS is measured per child. The CPU saving is one minus the median
of paired after/before ratios. Compare each pair under the same load.
Inspect the generated `divmod.ll` and `objdump -d` output for `divmod.o`.

Every execution checks its checksum against the following Python model.
For a single input, `divmod 0 -9` with divisor 8 prints -2 and 7.

```python
for divisor in (2, 8, 256):
    state, checksum = 42, 0
    for _ in range(40_000_000):
        state = (state * 48271) & 2147483647
        q, r = divmod(state - 1073741824, divisor)
        checksum += q ^ r
    print(divisor, checksum)
```
