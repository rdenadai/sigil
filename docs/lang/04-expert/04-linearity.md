# Linear and Affine Values

**Status: reserved.** See [SEP-025](../../proposals/025-linear-types.md).

Linear values must be consumed exactly once. Affine values may be consumed at
most once. These constraints make ownership and resource transfer visible to
the type checker.

```sigil
# Proposed declarations:
linear let handle: FileHandle
affine let connection: Connection
```

The ownership model is design-only. See
[`23-linear-types.sl`](../../examples/04-expert/23-linear-types.sl).

[Previous: Regions](03-regions.md) | [Expert](README.md) | Next: [Hot reload](05-hot-reload.md)

Designed in: [SEP-025: Linear and Affine Values](../../proposals/025-linear-types.md).
