# Generics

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

Type parameters may be bounded by structural protocols. Use `T: Protocol` in
the type parameter list; parameters without a bound remain unrestricted. This
form works for functions and classes, with multiple parameters allowed:

```sigil
fn length_of[T: Sized, U](value: T, fallback: U) -> int32:
    return 0

class Holder[T: Sized, U]:
    value: T
```

At each explicit call or class instantiation, the concrete argument must have
every required protocol field and method with a matching signature. Protocol
bounds do not currently enable member lookup through `T` inside a generic body;
use the bound for validation only.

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

Not supported in v1:

- Variance and default type arguments.
- Overloads or higher-kinded types.
- Runtime reflection over type arguments.
- Generic records. Records are specified separately.
