---
sep: 021
status: implemented
proposed: 2026-09-15
approved: 2026-09-15
implemented: 2026-09-22
superseded-by:
categories: [type-system]
depends-on: [007]
related: [012, 017, 050]
---
# Generics

> **Status:** implemented

**Guide:** [Generics](../lang/03-advanced/06-generics.md). **Example:** [`20-generics.sl`](../examples/03-advanced/20-generics.sl).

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

A specialized body asks for the specializations it uses. The compiler starts at
the concrete code of every module and follows these requests through functions,
classes, and generic methods until no new one appears, so a body may apply any
generic class or function, of any module, to its own type parameters. A class
request includes its bases, its fields, and all its methods, called or not. The
arguments can be written, as in `Other[T](value)`, or inferred, as in
`Other(value)`. A generic local function is
specialized the same way, once for its own arguments and those of the bodies
around it.

Requests whose type arguments grow at each step never end. The compiler stops
when a type argument is nested more than 32 levels, or has more than 2000 parts,
and reports `E0379` at the code that made the request. A generic local function that
calls itself with a larger type grows as well. Generic
methods exist for every specialization of their class, so a method of `Box[T]`
that builds `Box[Pair[T, U]]` grows too; a top-level function does not.

Every call infers type parameters of its own. They are never the ones of the
caller, not even in a recursive call: in `fn two[T](v: T) -> list[T]`, the call
`id(v)` of `fn id[T](v: T) -> T` returns the `T` of `two`, also where a `list[T]`
is expected. An argument that leaves a parameter open, as `[]` does, takes it
from the other arguments, then from the expected type. A plain value given for an
`Option[T]` decides `T` last, because it would also fit an `Option` of a wider
type: with `fn first[T](a: T, b: Option[T])`, `first(w, 1)` takes `T` from `w`, and
with `fn only[T](b: Option[T])`, `only(1)` has `T` as `int32`. A written type
argument that names no type is `E0361`.

A parameter that only a bound names comes from the methods that the bound requires.
With `fn first[E, T: Iterable[E]](values: T)`, the call `first(names)` finds `T` in the
argument and `E` in the return type of `iter` of that type. The same holds for an
argument of type `Iterable[E]`. The arguments decide first, so in
`fn find[E, T: Iterable[E]](values: T, value: E)` a wrong `value` does not fit the bound.

A type parameter of a method hides one of its class with the same name; they stay
different types. An override may name the type parameters of the method
differently.

`self` and `Self` in a method of `Box[T]` are `Box[T]`. The static type stays the
class that declares the method when a subclass inherits it.

Type parameters of a method are matched by position in an override, which may
rename them. Their number and their bounds must be the same (`E0377`).

Type parameters may be bounded by structural protocols. Use `T: Protocol` or
`T: Protocol[Arguments]` in the type parameter list; parameters without a bound
remain unrestricted. This form works for functions and classes, with multiple
parameters allowed:

```sigil
protocol Container[T]:
    fn get(self, index: int32) -> T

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
- Explicit type applications and inference. A number literal takes the type that the other
  arguments decide ([SEP-003](003-primitive-types.md)). A new `Ok(value)` or `Err(error)` gives its
  payload to the inference: `first(Ok([1]), [2])` binds `T` to `list[int32]`. The type that a
  place declares for a new object comes first, also as the only such member of a `Union`:
  `let d: Two[int64] = Two(1, Ok(2))` needs nothing from its arguments.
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

## Bounds

A bound names a protocol that the type argument must satisfy. `&` joins several,
as it joins effects:

```sigil
fn show[T: Named & Source[string]](value: T) -> string:
    return `{value.name()}: {value.get()}`
```

`T` has the members of all of them, and a value of `T` converts to each, and to
the parents of each ([SEP-017](017-protocols.md#protocols-that-extend-others)).

- A bound can use the other type parameters of the same declaration:
  `fn first[T, S: Source[T]](source: S) -> T`.
- A static requirement is called on the parameter: `T.default()`.
- A type parameter that is passed on needs the same protocols by name. With
  `protocol Both(A, B)`, a `T: A & B` does not satisfy `U: Both`. A class with the
  members of `A` and `B` satisfies both.
- The bounds of an overriding method are those of the overridden one, in the same
  order.
- A bound that is not a protocol is `E0372`; a repeated one, or two bounds that
  require one name with different signatures, is `E0386`.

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

A name in brackets always binds an associated type, so it belongs to a protocol. The
type parameters of a function, a class, a record or an enum are given by position:
`make[T=string](1)` parses, and is `E0372`.

## Revision history

### Update — 2026-12-28

- Linked generic declarations to functions, classes, protocols and GADTs.
