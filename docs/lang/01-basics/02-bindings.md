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

Tuple and record values can be destructured with `let`. A final `...rest`
captures the remaining elements of a fixed tuple as another fixed tuple:

```sigil
let (first, ...rest) = (1, 2, 3)
let Point { x, y: vertical } = point
```

Patterns can be nested, use `_` to discard values, and appear at module scope
or after `export`; `export let` exports every binding, excluding discards.
`(name)` groups a pattern, `(name,)` matches a singleton tuple, and
`(...rest,)` captures the entire tuple. An empty rest has type `tuple[]`.
Bindings can be reassigned, but extracted frozen values stay frozen. `const`,
class patterns, and variadic tuple destructuring are not supported. See
[SEP-033](../../proposals/033-surface-ergonomics.md)
and [`18-destructuring.sl`](../../examples/02-intermediate/18-destructuring.sl).

[Previous: Layout](01-layout.md) | [Basics](README.md) | Next: [Values](03-values.md)
