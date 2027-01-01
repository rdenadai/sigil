# Trimming runtime strings (#689)

Use the same Sigil source in both checkouts. From this checkout, with the
baseline in a separate worktree and the same Python environment active:

```sh
source_file="$PWD/tests/benchmarks/trim/trim.sl"
out=$(mktemp -d)
(cd /path/to/baseline && python -m src.main "$source_file" --optimize --build-dir "$out/before")
python -m src.main "$source_file" --optimize --build-dir "$out/after"
python tests/benchmarks/trim/measure.py "$out/before/trim" "$out/after/trim" > "$out/samples.jsonl"
```

The runner also accepts extra binaries. Each iteration adds the scalar
lengths of all three results. Each case uses a runtime argument and compares
the checksum with Python for these inputs, whose whitespace semantics agree
with Sigil's. The runner checks one warm-up per build and case, then shuffles
build order within seven paired trials. Compare CPU and wall seconds within
each case by trial. Peak RSS includes launcher overhead and does not measure
allocation traffic. Timing stays outside CI.
