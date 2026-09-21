# Junctions

**Status: reserved.** See [SEP-019](../../proposals/019-junctions.md).

Junction types express a value accepted by any member (`any`) or all members
(`all`). They are intended for concise type composition and validation without
introducing a nominal wrapper.

```sigil
# Proposed syntax:
let accepts_any = any(1, -2, 3)
let accepts_all = all(1, 2, 3)
```

Junction syntax is not accepted by the current parser. The design example is
[`18-junctions.sl`](../../examples/03-advanced/18-junctions.sl).

[Previous: Result](03-result.md) | [Advanced](README.md) | Next: [Custom literals](05-custom-literals.md)
