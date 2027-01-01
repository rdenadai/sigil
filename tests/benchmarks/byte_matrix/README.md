# Byte matrices

[SEP-059](../../../docs/proposals/059-numeric-matrices.md#byte-matrices) asks for the time and peak memory of `+`,
`sum`, and `matmul` for `byte` and `int32` on the same shapes. Run it with the compiler written in Sigil, on Linux with
`/usr/bin/time`:

```sh
python tests/benchmarks/byte_matrix/measure.py path/to/sigil
```

## Results, 2026-12-31

Median of five runs, LLVM 21, 12 processors, with a load average of about 7 from other work. `+` and `sum` take
4096 x 4096 matrices 20 times, and `matmul` 512 x 512 matrices 5 times.

| Build | Operation | byte | int32 |
| --- | --- | --- | --- |
| normal | `+` | 0.670 s, 50 MiB | 3.160 s, 194 MiB |
| normal | `sum` | 0.290 s, 34 MiB | 0.279 s, 130 MiB |
| normal | `matmul` | 0.784 s, 4 MiB | 0.548 s, 5 MiB |
| `--optimize` | `+` | 0.196 s, 50 MiB | 0.948 s, 194 MiB |
| `--optimize` | `sum` | 0.164 s, 34 MiB | 0.176 s, 130 MiB |
| `--optimize` | `matmul` | 0.509 s, 4 MiB | 0.527 s, 5 MiB |

Element-wise `byte` is not slower than `int32`. `matmul` of bytes is slower in a normal build, and no speed gain
is promised for it.
