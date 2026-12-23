# Bindings and Assignment

**Status: implemented.** See [SEP-002](../../proposals/002-variables.md).

Use `let` for a binding and `const` for a constant. A type annotation is
optional when the initializer gives the analyzer enough information. Use `=`
for the first write and `:=` to reassign an initialized mutable binding.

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

A constant array, list, set or map also keeps its content: a method that changes
it, such as `append`, does not compile when called on the constant. The same
applies to a `const` field of a class and to the fields of a record. Another
name for the same collection can still change it, for example a parameter of a
function that receives it. A constant that holds a class object only fixes the
name; the fields of the class follow their own declarations.

`let` bindings are assignable in current programs; `const` expresses a value
that must not be reassigned. Scalar `:=` is an expression; destructuring `:=`
is a statement. Reassigning a value with an incompatible type is rejected
during semantic analysis.

## Destructuring

Tuple, record, and class values can be destructured with `let` or `const`. A final `...rest`
captures the remaining elements of a fixed tuple as another fixed tuple:

```sigil
let (first, ...rest) = (1, 2, 3)
let Point { x, y: vertical } = point
```

Patterns can be nested, use `_` to discard values, and appear at module scope
or after `export`; `export let` and `export const` export every binding, excluding
discards. Each binding introduced by `const` is non-reassignable, including
through imports and reexports.
`(name)` groups a pattern, `(name,)` matches a singleton tuple, and
`(...rest,)` captures the entire tuple. An empty rest has type `tuple[]`.
Bindings introduced by `let` can be reassigned, but extracted frozen values stay
frozen. Class patterns require a statically compatible receiver and obey ordinary
field visibility; extracted values are not aliases of field slots. For a nonempty
`tuple[T, ...]`, `(head, ...tail)` is supported: `tail` has type
`Option[tuple[T, ...]]` and is `None` when no elements remain. `(...rest,)`
binds the whole variadic tuple. Exact-length variadic patterns and prefixes
longer than one are rejected, because a variadic tuple only guarantees one
element. See
[SEP-033](../../proposals/033-surface-ergonomics.md)
and [`18-destructuring.sl`](../../examples/02-intermediate/18-destructuring.sl).

Existing mutable bindings can be updated together with a tuple, record, or
class pattern:

```sigil
let left = 1
let right = 2
(left, right) := (right, left)
```

The right side is evaluated once and all values are prepared before any target
is written. Targets must be distinct initialized mutable names; `_` discards a
value. Destructuring assignment is a statement, not an expression.

With [effects](../04-expert/01-effects.md), each resumed branch applies the
pattern to its own completed initializer. If a handler aborts before the
initializer completes, no binding or destination is published. Inside a handler
clause, a pattern can destructure the value returned by `resume`.

[Previous: Layout](01-layout.md) | [Basics](README.md) | Next: [Values](03-values.md)

Designed in: [SEP-002: Variables and Constants](../../proposals/002-variables.md), [SEP-033: Surface Ergonomics](../../proposals/033-surface-ergonomics.md).
