# Hygienic Macros

**Status: reserved.** See [SEP-027](../../proposals/027-macros.md).

Macros transform syntax before semantic analysis. Hygienic expansion prevents
names introduced by a macro from accidentally capturing names in the call
site.

```sigil
# Proposed shape:
macro fn unless(condition, body):
    if not condition:
        body
```

Macro parsing and expansion are not implemented. See
[`25-macros.sl`](../../examples/04-expert/25-macros.sl).

[Previous: Hot reload](05-hot-reload.md) | [Expert](README.md) | Next: [Iterators](07-iterators.md)
