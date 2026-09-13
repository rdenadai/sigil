# Classes

> **Status:** parser-only

Classes provide nominal state, methods, visibility modifiers, static members,
and inheritance syntax. Abstract classes provide a nominal base contract that
cannot be instantiated directly.

Instance methods declare their receiver explicitly as the first parameter.
`self` is valid in an instance method and is not valid in a regular function
or static method. `Self` is a separate case-sensitive type name.

```sigil
class Person:
  pub name: string

  fn new(name: string):
    self.name := name

  fn greeting(self) -> string:
    return `Hello {self.name}`
```

Static methods do not receive an instance receiver:

```sigil
class Math:
  static fn double(value: int32) -> int32:
    return value * 2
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

There is no `private` keyword. Omitting `pub` is the explicit language default:
public API surface must be declared rather than inferred. Access checking is an
analyzer rule; the parser records the choice in the member's `is_pub` metadata.

## Abstract Classes

An abstract class may contain concrete methods and bodyless method signatures.
Every concrete subclass must implement inherited abstract methods before it can
be instantiated:

```sigil
abstract class Shape:
  fn area(self) -> float64

  fn describe(self) -> string:
    return 'shape'

class Circle(Shape):
  radius: float64

  fn area(self) -> float64:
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
An abstract method is a declaration-only member and must omit its colon and
indented body. Abstract members are currently reserved by the lexer and
normative grammar; parser and analyzer support remain pending.

Class analysis, constructors, inheritance behavior, and member code generation
remain incomplete.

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
  fn describe(self) -> string:
    return `{super.describe()} left`

class Right(Root):
  fn describe(self) -> string:
    return `{super.describe()} right`

class Diamond(Left, Right):
  fn describe(self) -> string:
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

The cooperative call path is:

```text
Diamond.describe()
  -> Left.describe()
     -> Right.describe()
        -> Root.describe()
```

### Cooperative `super`

`super.method(...)` continues lookup at the next class in the active MRO. It is
not a hard-coded call to one named parent. Each override should call `super` if
it wants the rest of the inheritance chain to run:

```sigil
class Root:
  fn initialize(self):
    log('root')

class Left(Root):
  override fn initialize(self):
    super.initialize()
    log('left')

class Right(Root):
  override fn initialize(self):
    super.initialize()
    log('right')

class Diamond(Left, Right):
  override fn initialize(self):
    super.initialize()
    log('diamond')
```

The intended output is `root`, `right`, `left`, `diamond`. Each base runs once
because C3 and cooperative `super` share one active resolution chain.

### Cooperative Constructors

Constructors follow the same explicit cooperative rule. The runtime does not
automatically invoke every base constructor. Each class calls
`super.new(...)` when it wants the next constructor in the MRO to participate:

```sigil
class Root:
  fn new():
    log('root')

class Left(Root):
  fn new():
    super.new()

class Right(Root):
  fn new():
    super.new()

class Diamond(Left, Right):
  fn new():
    super.new()
```

Every constructor should be compatible with the arguments forwarded through
the chain. Omitting `super.new()` intentionally stops base initialization;
passing incompatible arguments is an analyzer error.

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

When a class instance is stored in a tuple, the tuple's deep immutability takes
precedence: its fields become read-only through the tuple and nested references
are frozen recursively. See [Collections](08-collections.md).
