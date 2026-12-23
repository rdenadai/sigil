# Custom Numeric Literals

**Status: implemented.** See [SEP-020](../../proposals/020-custom-numeric-literals.md).

Custom numeric literal suffixes map an integer or float payload to a declared
result type. The conversion expression expands at the use site, with `$value`
replaced by the payload. It can build domain values or return a numeric result
for arithmetic.

```sigil
record Meter:
    value: float64

literal s: float64 = $value
literal m: Meter = Meter { value: $value }

fn main() -> None:
    let timeout = 30s
    let distance = 5m
```

Suffixes are module-scoped. Export them with `export literal` and activate them
in other modules with `from units import m`. Import aliases change suffix
spelling only. The exact suffix `i` remains a complex literal. Direct unary
minus negates the numeric payload (`-10m`); parentheses negate the converted
result (`-(10m)`). See the executable
[`19-custom-numeric-literals.sl`](../../examples/03-advanced/19-custom-numeric-literals.sl).

[Previous: Junctions](04-junctions.md) | [Advanced](README.md) | Next: [Generics](06-generics.md)

Designed in: [SEP-020: Custom Numeric Literals](../../proposals/020-custom-numeric-literals.md).
