# Generics

**Status: implemented.** See [SEP-021](../../proposals/021-generics.md).

Generic declarations use bracketed type parameters. The compiler specializes
generic functions and classes for the concrete types used at a call site.
Bounds constrain a type parameter to a protocol or required capability.

```sigil
class Box[T]:
    value: T

    fn new(value: T):
        self.value = value

fn identity[T](value: T) -> T:
    return value

fn main() -> int32:
    let box: Box[int32] = Box[int32](identity(42))
    return box.value
```

Generic classes and protocol specializations are covered by
[`20-generics.sl`](../../examples/03-advanced/20-generics.sl) and the advanced
protocol examples.

Type parameters are inferred from arguments when possible. Add an explicit
specialization, as `Box[int32]` does above, when inference is ambiguous.
A declared type also selects it: `let box: Box[int64] = Box(3)` builds a
`Box[int64]`. Generic classes are invariant, so `Box[int32]` is not assignable
to `Box[int64]`.

A generic function can name its own type parameter in a class it builds:
`fn wrap[T](value: T) -> Box[T]: return Box[T](value)` builds a `Box[int32]`
for `wrap(1)`. A top-level generic function can do this with any class. A
method can only build its own class with its own parameters, as `Box[T](value)`
inside `Box[T]`; anything else gets "Could not infer type parameter".

A static method of a generic class is called on one specialization, so the type
arguments are always written: `Box[int32].of(3)`. `Box.of(3)` is an error
(`E0372`), even when the argument would tell the type.

Generic support is partial: the examples cover functions, classes, bounds, and
protocol specialization, while some future combinations remain proposal work.

[Previous: Custom literals](05-custom-literals.md) | [Advanced](README.md) | Next: [Row types](07-row-types.md)
