---
sep: 021
status: implemented
proposed: 2026-09-15
approved: 2026-09-15
implemented: 2026-09-22
superseded-by:
---
# Generics

> **Status:** implemented

Generic functions and classes are specialized at compile time. Type arguments
can be written explicitly or inferred from arguments and expected result types.

```sigil
fn identity[T](value: T) -> T:
    return value

let number: int32 = identity(42)
let text: string = identity[string]('sigil')
```

Generic classes use the same syntax. Their layouts, constructors, fields, and
methods are specialized for each concrete application.

```sigil
class Box[T]:
    value: T

    fn new(value: T):
        self.value = value

    fn get(self) -> T:
        return self.value

let box: Box[int32] = Box[int32](42)
let value: int32 = box.get()
```

A static method belongs to one specialization, so its call names the type
arguments before the member. They are never inferred, and leaving them out is an
error (`E0372`):

```sigil
class Box[T]:
    value: T

    fn new(value: T):
        self.value = value

    static fn of(value: T) -> Box[T]:
        return Box[T](value)

let box = Box[int32].of(3)
```

A generic class cannot declare static fields (`E0381`, SEP-012).

The same form works through a module, as `boxes.Box[int32].of(3)`, and for an
inherited static method, as `IntBox.of(3)` when `IntBox` extends `Box[int32]`.
A method body is specialized with its class only, so a class application in it
may name the class's own parameters just for the class itself: `Box[T]` inside
`Box[T]`, not `Other[T]`.

Type parameters may be bounded by structural protocols. Use `T: Protocol` or
`T: Protocol[Arguments]` in the type parameter list; parameters without a bound
remain unrestricted. This form works for functions and classes, with multiple
parameters allowed:

```sigil
fn length_of[T: Sized, U](value: T, fallback: U) -> int32:
    return 0

class Holder[T: Sized, U]:
    value: T

fn first[T: Container[int32]](value: T) -> int32:
    return value.get(0)
```

At each explicit call, class instantiation, or generic annotation, the concrete
argument must have every required protocol field and method with a matching
signature. Protocol bounds enable member lookup through `T` inside a generic
body.

Generic inheritance composes type arguments through the inheritance chain:

```sigil
class Base[T]:
    value: T

    fn new(value: T):
        self.value = value

class IntBase(Base[int32]):
    fn new(value: int32):
        super(value=value)
```

Supported in v1:

- Generic functions and classes.
- Generic instance and static methods.
- Explicit type applications and inference.
- Nested collection and algebraic types.
- Parameterized inheritance and C3 method resolution.
- Structural protocol bounds on generic functions and classes.
- Compile-time monomorphization.
- Generic record specialization and inference.

Generic classes are invariant: `Box[int32]` is not assignable to `Box[int64]`,
and `Box[Dog]` is not assignable to `Box[Animal]`. Each specialization has its
own layout, and a shared object cannot be copied without losing its identity.
A declared type selects the specialization that a constructor call creates, so
`let box: Box[int64] = Box(3)` builds a `Box[int64]`.

Not supported in v1:

- Variance and default type arguments.
- Overloads or higher-kinded types.
- Runtime reflection over type arguments.
- Record methods, inheritance, and recursive layouts remain deferred.

## Generic protocols

A protocol may declare an associated type via `type Item`, and the type
argument at a use site binds the association explicitly:

```sigil
protocol Producer:
    type Item
    fn get(self) -> Item:
        ...

fn read_int(value: Producer[Item=int32]) -> int32:
    return value.get()
```

The same protocol specializes differently for `Item=string` and
`Item=int32`. A `Box[T]` class satisfies both specializations at
different use sites, producing distinct witnesses and distinct code
paths.
