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
- Compile-time monomorphization.

Not supported in v1:

- Type bounds or constraints.
- Variance and default type arguments.
- Overloads or higher-kinded types.
- Runtime reflection over type arguments.
- Generic records. Records are specified separately.
