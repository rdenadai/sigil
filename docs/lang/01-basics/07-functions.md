# Functions and Lambdas

**Status: implemented.** See [SEP-007](../../proposals/007-functions.md).

Declare functions with `fn`, an optional parameter list, and a return type.
Parameters and returns can be typed. Functions support recursion, named and
default arguments, local definitions, captures, and lambda expressions.

```sigil
fn add(left: int32, right: int32 = 1) -> int32:
    return left + right

fn main() -> int32:
    let increment = lambda value: int32 -> int32 => value + 1
    return increment(add(40, right=1))
```

The compact lambda syntax varies by context; see the runnable programs
[`07-functions.sl`](../../examples/01-basics/07-functions.sl),
[`07b-named-and-default-arguments.sl`](../../examples/01-basics/07b-named-and-default-arguments.sl),
and [`07c-local-functions-captures-and-generics.sl`](../../examples/01-basics/07c-local-functions-captures-and-generics.sl).

Named functions use an indented block. Lambdas are expression-bodied and use
`lambda ... => expression`; they can capture values from their surrounding
scope. `Callable[A, B]` describes a callable accepting `A` and returning `B`.

[Previous: Control flow](06-control-flow.md) | [Basics](README.md) | Next: [Built-ins](08-builtins.md)
