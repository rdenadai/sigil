---
sep: 012
status: implemented
proposed: 2026-09-11
approved: 2026-09-11
implemented: 2026-09-18
superseded-by:
categories: [type-system]
depends-on: [007]
related: [017, 086]
---
# Classes

> **Status:** implemented

**Guide:** [Classes and Inheritance](../lang/02-intermediate/04-classes.md). **Example:** [`11-classes.sl`](../examples/02-intermediate/11-classes.sl).

Classes provide nominal state, methods, visibility modifiers, static members,
and inheritance syntax. Abstract classes provide a nominal base contract that
cannot be instantiated directly.

Instance methods may declare their receiver explicitly as the first parameter.
When omitted, the compiler supplies `self` for instance methods and
constructors. `self` is valid in an instance method and is not valid in a
regular function or static method. `Self` is a separate case-sensitive type
name.

```sigil
class Person:
  pub name: string

  fn new(name: string) -> Self:
    self.name = name
    return self

  fn greeting(self) -> string:
    return `Hello {self.name}`
```

Static methods do not receive an instance receiver:

```sigil
class Math:
  static fn double(value: int32) -> int32:
    return value * 2
```

`new` is the instance constructor; `Door.new(1)` is the same call as `Door(1)`. Its return type is implicitly `Self` when
omitted. `-> Self` and the current class name are valid explicit return types;
other return types are rejected (`E0378`). A missing or bare `return` in `new` returns
`self`, and `return self` is the same. Any other returned value is an error (`E0378`): to choose or
reuse an object, write a static method that returns it. In a parent constructor it ends only that constructor: the other parents and the body of the class still run.

In the body of a class, `Self` also stands before a static member: `Self.empty()` and
`Self.LIMIT` are those of the class that contains the code, with its own type arguments in a
generic class. It is not the class of the object: `Self` in a base class stays the base
class. `Self` alone, `Self(...)`, and `Self` outside a class are errors.

A class declares each of its fields once (`E0360`). A derived class may declare the field
of a base again, with the same type. A field and a method never share a name: in one class
it is `E0360`, and it is `E0377` when a member would hide one of the other kind in a base,
or when two bases bring one each.

A method can have the name of a reserved word, such as `match` or `handle`, but not `self` or
`super` ([SEP-073](073-regular-expressions.md#two-additions-to-the-language)). So can a field with a
written type.

A field needs a type (`E0373`), also when it has an initializer. A class without members of its own
has `pass` or `...` in its body, as `class Closed(Problem): pass` on two lines. Neither declares
anything. A field named `pass` has its type behind the name: `pass: int32`.

Every non-`Option` field declared directly by a class must have a parameter with
the same name and type in `new`, unless it has a field initializer. Derived
constructors may also declare parameters used to provide values to `super`.
Parameters do not assign fields automatically: assignments such as
`self.name = name` are explicit. `=` gives a field its first value, and `:=`
replaces the value of a field that has one (`E0367` for the other way round).

Fields with initializers use that value for each new instance. An `Option[T]`
field without an initializer starts as `None`; an initializer for `Option[T]`
must have type `T`. Other fields without an initializer must be assigned by
`new` before the instance is returned.

**Fields without a value.** While a field of the object has no value, code that
the constructor runs must not be able to see it (`E0367`). Until then, `new` can
use `self` only to set fields, to read fields that are set, and to call methods.
Such a method, and the methods that it calls on `self`, must follow the same rule:
they read and replace only fields that are set. Any other use of `self` is
an error, since the code that gets the object could read the field: as an
argument, a stored or returned value, a text, or a name in a local function.

- A field with an initializer and an `Option` field have a value before `new`
  starts. An initializer that calls a method runs earlier: only the fields
  above it, and those of the bases, have a value.
- A method that a subclass overrides is checked for each class of the program.
  `super(...)` runs before the subclass sets its own fields. So when the
  constructor of a base calls a method, and the override reads a field that only
  the `new` of the subclass sets, the error is at the `super(...)` of the subclass, or at
  the class if it has none. The same holds when the base uses `self` as a value.

**Code without an object.** `self` and `super` are an error (`E0361`) in a `static`
method, with its defaults and contracts, and in the default of a static field. The
same holds for the defaults and the `requires` of `new`, which run before the object
exists. The initializer of a field and the defaults of other methods can use them.

**Effect typing ([SEP-022](022-effects.md)):** field
initializers selected for the concrete layout after C3 and field redeclarations
run before the `new` body. Only their effects contribute to construction: an
inherited initializer replaced or removed by a redeclaration does not run and
adds no effect. A later assignment in `new` does not undo the selected
initializer's effects. Inferred `Blocking` rejects construction in an async
Task but remains valid in synchronous code.

Managed fields, including class values and managed `Option[T]` payloads, are
released when their owning instance is destroyed. Replacing a managed field
releases its previous value. A field redeclaration in a derived class must keep
the inherited field type; changing that type is rejected because it would
change the concrete layout seen by inherited methods.

```sigil
class Person:
  name: string = 'Unknown'
  age: int32
  nickname: Option[string]

  fn new(name: string, age: int32, nickname: Option[string]):
    self.age = age
```

## Visibility

Class members are private by default. `pub` is an explicit opt-in modifier for
both attributes and methods:

```sigil
class Account:
  balance: int32
  pub owner: string

  fn deposit(self, amount: int32):
    self.balance += amount

  pub fn current_balance(self) -> int32:
    return self.balance
```

| Declaration | Visibility |
|---|---|
| `name: string` | Private |
| `pub name: string` | Public |
| `fn save(self)` | Private |
| `pub fn save(self)` | Public |
| `static fn make()` | Private |
| `pub static fn make()` | Public |
| `pub const VERSION: string` | Public and immutable |
| `fn new(...)`, `pub fn new(...)` | Public |

There is no `private` keyword. Omitting `pub` is the explicit language default:
public API surface must be declared rather than inferred. Access checking is an
analyzer rule; the parser records the choice in the member's `is_pub` metadata.

A constructor is the exception: it is always public, and `pub` before it changes
nothing. A class that another module can name is a class that it can make. A
module that wants to keep the making of its objects to itself does not export the
class, and exports a function that returns them. Other modules can use the public
members of such an object, but cannot name its class.

## Abstract Classes

An abstract class may contain concrete methods and methods marked as abstract.
Every concrete subclass must implement inherited abstract methods before it can
be instantiated:

```sigil
abstract class Shape:
  fn area(self) -> float64:
    pass

  fn describe(self) -> string:
    return 'shape'

class Circle(Shape):
  radius: float64

  fn new(radius: float64):
    self.radius = radius

  override fn area(self) -> float64:
    return 3.14 * self.radius * self.radius
```

| Form | Can instantiate | Has a body | Requires subclass implementation |
|---|---:|---:|---:|
| Concrete class | Yes | Yes | No |
| Abstract class | No | Optional | Yes, for abstract members |
| Abstract method | No direct call | No | Yes |
| Concrete method | Yes | Yes | No |

The following is invalid because `Shape` has no complete runtime
representation:

```sigil
let shape = Shape()
```

An abstract class can still define state, constructors, and concrete behavior.
An abstract method must use a colon and indented block. A block containing only
`pass`, `...`, or bare `return` marks the method as declaration-only. Methods
without this colon-and-block form are invalid.

`main()` and `main() -> None` represent a no-value entry point. `return`,
`return None`, or no return all generate native status code `0`. To return a
custom process status, declare `main() -> int32`.

## Inheritance and MRO

Classes may inherit from more than one base class. The base list is ordered and
uses **C3 linearization** to produce the method resolution order (MRO). C3
preserves the declared base order, keeps each class once, and rejects an
inconsistent hierarchy instead of choosing an arbitrary method.

```sigil
class Root:
  fn describe(self) -> string:
    return 'root'

class Left(Root):
  override fn describe(self) -> string:
    return `{super.describe()} left`

class Right(Root):
  override fn describe(self) -> string:
    return `{super.describe()} right`

class Diamond(Left, Right):
  override fn describe(self) -> string:
    return `{super.describe()} diamond`
```

The MRO for `Diamond` is:

```text
                  Root
                 /    \
              Left    Right
                 \    /
                Diamond

MRO: Diamond -> Left -> Right -> Root
```

Method lookup checks that sequence from left to right. A method in `Diamond`
therefore calls `Left`, then `Right`, then `Root` when every implementation
cooperates with `super`.

**Effect typing ([SEP-022](022-effects.md)):** an override
may remove effects but cannot add any effect absent from the inherited method,
including inferred `Blocking`. Calls through a base-typed value retain the
base method's effect upper bound, so dynamic dispatch cannot hide a blocking
subclass method.

An override of `clone` with the core signature returns its own class, and a concrete
subclass needs one ([SEP-058](058-core-protocols.md#cloning)).

When C3 selects an inherited method without a new override, that winning
method must also have effects within every same-name contract exposed by the
derived class's bases. This includes effects inferred from method bodies, so
multiple inheritance cannot hide `Blocking` from a base-typed call.

The cooperative call path is:

```text
Diamond.describe()
  -> Left.describe()
     -> Right.describe()
        -> Root.describe()
```

### Object layout

An object is one allocation, whatever class a reference to it names. It holds a
reference count, a pointer to the vtable of its class, an identity, and the
fields of all its classes, the last base of the resolution order first. A
conversion to a base does not change the pointer, so identity, release, and
freezing work the same through every base.

With single inheritance the layout of a base is a prefix of the layout of its
subclass. Fields and methods keep their index, and code that knows the object
as the base uses that index directly.

With several bases only one of them can be that prefix. The compiler knows all
classes of a program, so it finds the fields that some subclass keeps at
another index than the base does. Only these *displaced* fields cost more: code
that knows the object as such a base asks `sigil_class_field_offset`, which
reads the offset from a table in the vtable. A class with several bases, and
every subclass of one, finds its methods in the vtable by name instead of by
index. Hierarchies with single inheritance keep the direct access and their
size.

Two bases that declare a field with the same name share one field. Its type must
be the same in both, and so must `const`; and a generic base must have the same type arguments
wherever it appears in the hierarchy; anything else is an error (`E0377`).

An inherited method that calls `super` is compiled again for each class with
several bases, because its next method depends on the class of the object.

`super` may call a generic method, with any type arguments. It names one
implementation and not a slot, so only the methods that such a call can reach are
compiled for them, and not the overrides of every subclass.

### Cooperative `super`

`super.method(...)` continues lookup at the next class in the active MRO. It is
not a hard-coded call to one named parent. Each override should call `super` if
it wants the rest of the inheritance chain to run:

```sigil
class Root:
  fn initialize(self):
    print('root')

class Left(Root):
  override fn initialize(self):
    super.initialize()
    print('left')

class Right(Root):
  override fn initialize(self):
    super.initialize()
    print('right')

class Diamond(Left, Right):
  override fn initialize(self):
    super.initialize()
    print('diamond')
```

The intended output is `root`, `right`, `left`, `diamond`. Each base runs once
because C3 and cooperative `super` share one active resolution chain.

The same named-argument rules apply to `super(...)`: positional values may be
used for single inheritance, while a multiple-inheritance pool must use names.
The call must be the first effective statement in `new` and may appear only
once.

`super` needs an instance method with a body. A call that finds an abstract
method is an error (`E0377`), also when only the order of a later class with
several bases leads there; that class is then rejected. A static method and the
constructor are called on their class, and not through `super` (`E0368`).

### Constructors And `super`

`super(...)` initializes the parent portion of the same instance. It does not
allocate another parent object. An explicit `super(...)` must be the first
effective statement in a derived `new`. Positional arguments are valid for
single inheritance; multiple inheritance requires named arguments so each
constructor in the MRO can consume its own values.

The arguments are evaluated as in every other call: once, from left to right as they are
written, and all of them before a parent runs. So `super(o=first(), m=second())` calls `first`,
then `second`, then the parents in their order, also when `m` belongs to the first parent. The
default of an omitted argument is evaluated when the constructor that declares it starts.

```sigil
class Root:
  fn new():
    return self

class Left(Root):
  fn new():
    super()

class Right(Root):
  fn new():
    super()

class Diamond(Left, Right):
  fn new():
    super()
```

The default of a field is evaluated again for each object that is built. With
`items: list[int32] = []` every object has a list of its own. With
`items: list[int32] = SHARED` every object holds the list of the variable
`SHARED`, so a change through one of them is visible through all.

If `super(...)` is omitted, the compiler continues through the remaining C3
constructor chain using explicit values, parameter defaults, and `None` for
uninitialized `Option` fields. Omitting it is an error when a required value
has no default. A value given to `super(...)` goes to the first constructor in
the order that has a parameter of its name, and is evaluated once. So a class
that omits `super(...)` builds its base the same way in every subclass. In
multiple inheritance, the first `super` call uses named
arguments so each constructor can consume its own values:

```sigil
class C(A, B):
  c: int32

  fn new(a: int32, b: int32, c: int32):
    super(a=a, b=b)
    self.c = c
```

A class that declares no `new` still runs the constructors of its bases. It
behaves as if it declared a `new` with the parameters that they require and
passed each value on by name:

```sigil
class Named:
  name: string

  fn new(name: string, times: int32 = 1):
    self.name = name

class Tagged(Named):       # fn new(name: string): super(name=name)
  tag: string = 'none'

let tagged = Tagged('a')
```

- With one base, the parameters are those of its constructor, declared or
  implicit. With several bases, they are those of every declared constructor
  in the C3 order, in that order. As in an explicit `super(...)`, this
  includes a value that one of these constructors passes to another itself;
  that inner value is the one used.
- A parameter with a default is not one of them: the base uses its default.
  Declare `new` to pass another value. Taking the optional parameters as well
  was considered; the default expression belongs to the module of the base and
  may use names that the subclass cannot see.
- Two constructors that take the same name cannot be combined when a value is
  required (`E0378` at the class), as in an explicit `super(...)`.
- The call must supply the required values (`E0306`). Constructing a class is
  an error when a field without an initializer belongs to a class without a
  constructor (`E0378` at the call).
- The effects of these constructors and of their defaults are effects of the
  construction. The fields of the subclass are initialized first.

**Effect typing ([SEP-022](022-effects.md)):** defaults
evaluated for omitted parent constructor arguments contribute their effects to
the derived construction call, whether `super(...)` is explicit or implicit.
An inferred `Blocking` effect in such a default rejects construction in an
async Task. Passing an explicit argument skips that default and its effects.

Each constructor in the concrete C3 chain runs once, against the concrete
class layout. There is no `__init__` syntax in Sigil. `**kwargs` and argument
splats are not supported.

The complete runnable constructor and method example is in
[`15-constructors-and-c3.sl`](../examples/02-intermediate/15-constructors-and-c3.sl).

### MRO Errors

The following hierarchy is rejected when no consistent C3 order exists:

```sigil
class A:
  pub value: int32

class B(A):
  pub b: int32

class C(A):
  pub c: int32

class Invalid(B, C, A):
  pub invalid: int32
```

A class cannot list the same base twice, inherit from itself, or create a cycle.
The analyzer reports these errors before method lookup or construction.

### Static fields

A `static` field belongs to the class, not to its instances. There is one
value for the program, read and written as `Counter.total`, also inside the
methods of the class and through a module as `stats.Counter.total`. A derived
class names the same value: `Child.total` is `Counter.total`.

```sigil
class Counter:
  pub static total: int32 = 0
  pub static const limit: int32 = 10

  fn new():
    Counter.total += 1
```

- The field is mutable like any other, and `const` makes it immutable. It is
  private to the module unless `pub`. It needs an initializer, except an
  `Option`, which starts as `None`.
- A field with a literal initializer is ready before the first statement of
  the module. Any other initializer runs once, where the class is declared,
  in order with the other statements of the module. A statement above the
  class that can reach such a field is rejected (`E0367`).
- A static field through an instance, and an instance field or method through
  the class, are errors (`E0368`).
- A class cannot declare a static field and another member with one name
  (`E0360`), nor hide an inherited member with a static field or the reverse
  (`E0377`).
- A static field is not a member that a protocol can require.
- A generic class cannot declare static fields (`E0381`). One value for each
  specialization, named as `Box[int32].count`, was considered: it needs an
  initialization order for specializations that other modules create.

An assignment target can name a field at any depth, also through a call:
`outer.inner.name := 'x'` and `outer.get().count += 1`. The value that holds
the field is evaluated once, before the assigned value, and a compound
assignment reads the field before it as well. The last name decides
the type, the visibility and whether the field is mutable.

When a class instance is stored in a tuple, the tuple's deep immutability takes
precedence: its fields become read-only through the tuple and nested references
are frozen recursively. See [Collections](009-collections.md).

## See also

- [Variables](002-variables.md) for `let instance: Class` and
  `self.field := value` assignments.
- [Functions](007-functions.md) for method signatures, named
  arguments, and default parameter values.
- [Decorators](014-decorators.md) for `@decorator` syntax above class
  declarations.
- [Abstract classes](../examples/02-intermediate/11b-abstract-classes.sl)
  for an end-to-end example using abstract methods and concrete subclasses.
- [Generic abstract classes](../examples/02-intermediate/11c-generic-abstract-classes.sl)
  for an abstract class with a virtual generic method.
- [C3 next-method resolution](../examples/02-intermediate/11d-c3-next-method-resolution.sl)
  for `super` skipping an intermediate base without the override.

## Revision history

### Update — 2026-12-28

- Recorded the function dependency for methods and linked protocols and method values.
