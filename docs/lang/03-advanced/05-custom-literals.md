# Custom Numeric Literals

**Status: reserved.** See [SEP-020](../../proposals/020-custom-numeric-literals.md).

Custom numeric literal suffixes let a type define how a literal is interpreted.
This is useful for units, fixed-point values, and domain-specific numeric
representations while keeping source code readable.

```sigil
# Proposed syntax:
let timeout = 30s
let distance = 5km
```

The `literal` declaration and suffix rules are not implemented. See
[`19-custom-numeric-literals.sl`](../../examples/03-advanced/19-custom-numeric-literals.sl).

[Previous: Junctions](04-junctions.md) | [Advanced](README.md) | Next: [Generics](06-generics.md)
