# Substring membership (#690)

Compile both programs in each checkout with the same Python environment
and LLVM tools. Set BEFORE to the absolute path of a clean baseline.
Repeat with LLVM 20 and LLVM 21 first on PATH.

```sh
here=$PWD/tests/benchmarks/substring
out=$(mktemp -d)
opt --version
llc --version | head -1
python -c 'import llvmlite; print(llvmlite.__version__)'
for program in search events; do
    (cd "$BEFORE" && python -m src.main "$here/$program.sl" --optimize --build-dir "$out/before")
    python -m src.main "$here/$program.sl" --optimize --build-dir "$out/after"
done
taskset -c 5 python "$here/measure.py" "$out/before" "$out/after" > "$out/samples.jsonl"
```

Choose an available CPU or omit taskset. Pass additional build directories
to include other candidates. The driver checks every output against Python,
warms each case once, then shuffles build order within ten paired trials.
Group JSON lines by case and trial to compare CPU seconds, wall seconds and
peak RSS in bytes. These include process startup and RSS can reflect the
launcher's high-water mark. Timing is outside CI.

The search program takes a repetition count, text and query at runtime.
It counts hits via `contains` and checks `in` separately. The workload covers
one-byte misses, overlapping and late hits, long repeated runs with mismatches
at different positions and hits at the first byte. The events program accepts
a repetition count and a query. It trims 1,024 Unicode messages per pass
and counts scalars in matching messages, so its timing includes allocation,
iteration and trimming as well as membership.
