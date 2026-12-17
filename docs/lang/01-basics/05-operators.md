# Operators

**Status: implemented.** See [SEP-004](../../proposals/004-operators.md).

Arithmetic operators include `+`, `-`, `*`, `/`, and `%`. Comparisons include
`==`, `!=`, `<`, `<=`, `>`, and `>=`. Boolean expressions use `and`, `or`, and
`not`. Bitwise operators and compound assignments are part of the language
surface.

Floating-point comparisons follow IEEE 754. NaN is different from every number
and from itself, so `x != x` is true only when `x` is NaN. Every other
comparison with NaN is false.

**Chained ordered comparisons are implemented** (see
[SEP-032](../../proposals/032-chained-comparisons.md)). Chains such as
`low <= value < high` compare adjacent operands, evaluate each operand once
from left to right, and stop at the first false comparison. Only `<`, `<=`,
`>`, and `>=` can be chained; equality, membership, and identity comparisons
remain binary.

```sigil
fn main() -> None:
    let value: int32 = 10
    let doubled = value * 2
    let is_large = doubled >= 20
    if is_large:
        print('large')
```

Assignment operators include `=`, `+=`, `-=`, `*=`, and `/=`. The walrus form
can bind while evaluating an expression. See
[`04-operators.sl`](../../examples/01-basics/04-operators.sl) for the full
surface. The `**=` compound operator remains a documented semantic gap; use
`x = x ** y` until that form is implemented.

## Optional access and fallback

**Status: partial.** See [SEP-033](../../proposals/033-surface-ergonomics.md).
`value?.member` accesses a member only when `value` is present. Method
arguments and defaults are not evaluated for `None`; optional results are
flattened. `value ?? fallback` unwraps one optional layer and evaluates the
fallback only for `None`.

Interaction with [effects](../04-expert/01-effects.md) is partial. Supported
optional method calls can suspend while evaluating arguments, including
multiple `perform` operations; arguments remain unevaluated for `None`.
Selected results and effectful `??` fallbacks support scalars and managed
values, including collections, records, and tuples. Other expression shapes
and value types may be rejected during code generation. See the
[SEP-033 effect integration notes](../../proposals/033-surface-ergonomics.md#partial-effect-integration)
for the covered forms.

[Previous: Strings](04-strings.md) | [Basics](README.md) | Next: [Control flow](06-control-flow.md)
