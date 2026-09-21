# Bindings and Assignment

**Status: implemented.** See [SEP-002](../../proposals/002-variables.md).

Use `let` for a binding and `const` for a constant. A type annotation is
optional when the initializer gives the analyzer enough information. `:=` is a
short declaration form. Existing mutable bindings can be assigned with `=`.

```sigil
fn main() -> None:
    let answer: int32 = 40
    let increment = 2
    let total = answer + increment
    print(total)
```

Constants communicate intent and cannot be reassigned. Scope follows the
containing function or block. See
[`02-variables.sl`](../../examples/01-basics/02-variables.sl).

`let` bindings are assignable in current programs; `const` expresses a value
that must not be reassigned. `:=` is useful for a short local declaration, but
it does not bypass type checking. Reassigning a value with an incompatible type
is rejected during semantic analysis.

[Previous: Layout](01-layout.md) | [Basics](README.md) | Next: [Values](03-values.md)
