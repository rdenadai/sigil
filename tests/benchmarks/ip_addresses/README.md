# IP addresses

```sh
uv run python tests/benchmarks/ip_addresses/measure.py > ip.json
```

`work.sl` builds normally and with `--optimize`. Each case runs six times, the first one is a warm-up, and the
runner checks what it prints. `lookups` asks whether an address is in a network, in both families, and
`reference` asks the same bit by bit over a `list[bool]`. The hosts cases pull from `::/1` and `::/0`.

## Recorded run

Linux x86-64, i7-8750H, LLVM 20, 2026-12-30, load 5.6. Medians of the CPU time in seconds.

| Case | Count | Normal | Optimized |
|---|---:|---:|---:|
| canonical literals, parse and format | 300,000 | 0.389 | 0.180 |
| malformed literals | 300,000 | 0.102 | 0.046 |
| `contains` | 2,000,000 | 0.121 | 0.055 |
| bit-by-bit reference | 2,000,000 | 0.208 | 0.084 |
| hosts of `::/1` | 1,000 | 0.001 | 0.001 |
| hosts of `::/0` | 1,000 | 0.001 | 0.001 |
| hosts of `::/0` | 1,000,000 | 0.189 | 0.102 |

Every case stayed under 18 MiB of peak memory, which is the floor of the runner: neither twice the prefix space
nor a thousand times the pulls grew it.
