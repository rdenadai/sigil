# Regions and Cleanup

**Status: reserved.** See [SEP-024](../../proposals/024-regions.md).

Regions provide a structured lifetime for temporary resources. `defer` runs
cleanup when leaving a region normally; `errdefer` runs cleanup while unwinding
an error path.

```sigil
# Proposed shape:
region file:
    defer file.close()
    use(file)
```

See [`22-regions-and-defer.sl`](../../examples/04-expert/22-regions-and-defer.sl)
for the design coverage program.

[Previous: Async](02-async.md) | [Expert](README.md) | Next: [Linearity](04-linearity.md)

Designed in: [SEP-024: Regions and Cleanup](../../proposals/024-regions.md).
