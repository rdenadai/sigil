# Hot Reload

**Status: reserved.** See [SEP-026](../../proposals/026-hot-reload.md).

Hot reload marks declarations that may be replaced while a process is running.
The design distinguishes live values from reloadable code and defines how state
survives a replacement.

```sigil
# Proposed declarations:
reloadable fn render() -> string:
    return 'current view'
```

See [`24-hot-reload.sl`](../../examples/04-expert/24-hot-reload.sl). Runtime
reload support is not available yet.

[Previous: Linearity](04-linearity.md) | [Expert](README.md) | Next: [Macros](06-macros.md)

Designed in: [SEP-026: Hot Reload](../../proposals/026-hot-reload.md).
