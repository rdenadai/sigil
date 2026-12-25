# Bindings and Assignment

**Status: implemented.** See [SEP-002](../../proposals/002-variables.md).

Use `let` for a variable and `const` for a name that never changes. The type is
optional when the value tells it. `=` gives the first value, and `:=` a new one:

```sigil
fn main() -> None:
    const increment = 2
    let total: int32 = 40
    total := total + increment
    print(total)
```

This prints `42`. A new value must fit the type of the variable. A name is visible
in the block that declares it and in the blocks inside. See
[`02-variables.sl`](../../examples/01-basics/02-variables.sl).

Without a value, `let total: int32` starts at `0`. A `bool` starts as `false`, a `string` is
empty, and a name of any other type needs a value.

A constant array, list, set or map also keeps its content: a method that changes
it, such as `append`, does not compile when called on the constant. The same
applies to a `const` field of a class and to the fields of a record. Another
name for the same collection can still change it, for example a parameter of a
function that receives it. A constant that holds a class object only fixes the
name; the fields of the class follow their own declarations.

## Ignore a value

`let _ = value` says that you do not need the value. No name keeps it, so it goes
away at once and not at the end of the block:

```sigil
let _ = files.pop()     # this file closes here
```

If another name still refers to the file, it stays open. To keep a value until the
end of the block, give it a name.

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

With a tuple literal on the right, each name takes the value itself, as in a plain
`let` or `:=`. Lists and objects stay the same ones and can change:

```sigil
let today = [1, 2]
let yesterday = [9]
(today, yesterday) := (yesterday, today)
today.append(10)     # [9, 10]
```

A tuple that something else holds or returns has
[frozen copies](../02-intermediate/01-collections.md#objects-and-collections-inside-collections), and so has a
`...rest`, which is a tuple. See
[`18b-swap-objects.sl`](../../examples/02-intermediate/18b-swap-objects.sl).

With [effects](../04-expert/01-effects.md), each resumed branch applies the
pattern to its own completed initializer. If a handler aborts before the
initializer completes, no binding or destination is published. Inside a handler
clause, a pattern can destructure the value returned by `resume`.

[Previous: Layout](01-layout.md) | [Basics](README.md) | Next: [Values](03-values.md)

Designed in: [SEP-002: Variables and Constants](../../proposals/002-variables.md), [SEP-033: Surface Ergonomics](../../proposals/033-surface-ergonomics.md).
