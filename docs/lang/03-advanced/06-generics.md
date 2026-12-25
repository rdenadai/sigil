# Generics

**Status: implemented.** See [SEP-021](../../proposals/021-generics.md).

Generic declarations use bracketed type parameters. The compiler specializes
generic functions and classes for the concrete types used at a call site.
Bounds constrain a type parameter to a protocol, or to several joined with `&`:
`T: Named & Priced`. See [Protocols](02-protocols.md#extending-protocols).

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
specialization, as `Box[int32]` does above, when inference is ambiguous. A plain
value given for an `Option[T]` parameter decides `T` when nothing else does. A number literal
takes the type that the [other arguments decide](../01-basics/03-values.md), so `both(0.1, rate)`
is a call with two `float64` values when `rate` is one.
A parameter that only a bound names, such as `E` in `[E, T: Iterable[E]]`, comes from
the type that satisfies the bound. A declared type also selects it: `let box: Box[int64] = Box(3)` builds a
`Box[int64]`. Generic classes are invariant, so `Box[int32]` is not assignable
to `Box[int64]`.

A generic function, or a method of a generic class, can name its own type
parameters in a class it builds. The class may come from another module:

```sigil
class Pair[A, B]:
    first: A
    second: B

    fn new(first: A, second: B):
        self.first = first
        self.second = second

    fn swap(self) -> Pair[B, A]:
        return Pair(self.second, self.first)

fn twin[T](value: T) -> Pair[T, T]:
    return Pair[T, T](value, value)
```

The type arguments can be written, as in `twin`, or left out when the values
decide them, as in `swap`.

In a declared type the arguments are always written: `Pair` or `list` alone, as the
type of a parameter, a field, or a result, is an error (`E0372`).

A generic function declared inside another function follows the same rules. It can
also use the type parameters of the function or method around it:

```sigil
fn labeled[T](value: T) -> Pair[T, string]:
    fn join[U](extra: U) -> Pair[T, U]:
        return Pair[T, U](value, extra)
    return join('label')
```

A specialized class compiles all its methods, also the ones that nothing calls.
So a class whose method builds a larger version of the class never ends, and is
an error (`E0379`):

```sigil
class Box[T]:
    value: T

    fn new(value: T):
        self.value = value

    fn wrap(self) -> Box[Box[T]]:
        return Box[Box[T]](self)
```

A top-level function, `fn wrap[T](box: Box[T]) -> Box[Box[T]]`, does the same
without the error, because each call compiles it for one type.

In a method of `Box[T]`, `self` and `Self` have the type `Box[T]`, also when a
subclass inherits the method. A method that returns `self` therefore gives a
`Box[T]`; calls on the result still run the overrides of the subclass.

An override may give the type parameters of a generic method other names. They
match by position: `override fn pair[X, Y](self, a: X, b: Y)` replaces
`fn pair[V, W](self, a: V, b: W)`. Their bounds must be the same, and
`super.pair(a, b)` runs the next method with type arguments of its own. A
generic method can be abstract, and a call of one infers its type arguments like
a call of a function:

```sigil
abstract class Shelf:
    fn wrap[T](self, item: T) -> list[T]:
        pass

    fn pair[T](self, item: T, change: Callable[T, T]) -> list[T]:
        return [...self.wrap(item), ...self.wrap(change(item))]

class Single(Shelf):
    override fn wrap[Item](self, item: Item) -> list[Item]:
        return [item]

fn main() -> None:
    print(Single().pair(1, lambda n => n + 1))
```

This prints `[1, 2]`. See
[`11c-generic-abstract-classes.sl`](../../examples/02-intermediate/11c-generic-abstract-classes.sl).

An object of a subclass is accepted where its base is, also as a member of a
union: with `class Names(Box[string])`, a `Names` converts to
`Union[Box[string], int32]`.

A static method of a generic class is called on one specialization, so the type
arguments are always written: `Box[int32].of(3)`. `Box.of(3)` is an error
(`E0372`), even when the argument would tell the type.

Generic support is partial: the examples cover functions, classes, bounds, and
protocol specialization, while some future combinations remain proposal work.

[Previous: Custom literals](05-custom-literals.md) | [Advanced](README.md) | Next: [Row types](07-row-types.md)

Designed in: [SEP-021: Generics](../../proposals/021-generics.md).
