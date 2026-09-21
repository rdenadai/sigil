# Operators

**Status: implemented.** See [SEP-004](../../proposals/004-operators.md).

Arithmetic operators include `+`, `-`, `*`, `/`, and `%`. Comparisons include
`==`, `!=`, `<`, `<=`, `>`, and `>=`. Boolean expressions use `and`, `or`, and
`not`. Bitwise operators and compound assignments are part of the language
surface.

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

[Previous: Strings](04-strings.md) | [Basics](README.md) | Next: [Control flow](06-control-flow.md)
