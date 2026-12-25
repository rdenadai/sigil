# Classes and Inheritance

**Status: implemented.** See [SEP-012](../../proposals/012-classes.md).

Classes group fields and methods. Methods receive `self`; constructors are
declared with `new`. Classes can inherit from multiple bases using C3 method
resolution, and `super` delegates to the next implementation.

```sigil
class Counter:
    value: int32

    fn new(value: int32):
        self.value = value

    fn current(self) -> int32:
        return self.value

fn main() -> int32:
    let counter = Counter(40)
    return counter.current() + 2
```

Abstract classes, generic classes, and managed fields have passing corpus
programs. See [`11b-abstract-classes.sl`](../../examples/02-intermediate/11b-abstract-classes.sl),
[`11c-generic-abstract-classes.sl`](../../examples/02-intermediate/11c-generic-abstract-classes.sl),
and [`11d-c3-next-method-resolution.sl`](../../examples/02-intermediate/11d-c3-next-method-resolution.sl),
along with the original [`11-classes.sl`](../../examples/02-intermediate/11-classes.sl).

## Receivers, `Self`, and `override`

An instance method may name its receiver as the first parameter, `fn
current(self)`, or leave it out, `fn current()`; the compiler supplies `self`
either way. Fields and other methods are still reached through it: write
`self.value` and `self.reset()`, since a bare `reset()` is not a method call.
A method can have the name of a reserved word, such as `match`, and so can a field with a written
type, `type: string = ''`. A function, a variable, and a parameter cannot.
A `static` method has no receiver and is called on the class. On a generic
class, write the type arguments: `Box[int32].of(3)`. It cannot use `self` or `super`
(`E0361`), and the defaults of the parameters of `new` cannot either: they run before
there is an object.

A class with no members of its own has `pass` as its body:

```sigil
class Shape:
    pass

class Square(Shape):
    pub side: int32 = 1
```

The order of the members does not matter: a method may call one that the class
declares later. Functions and methods may also use a class that follows them in
the file.

Field initializers are the exception. They run from top to bottom, so an
initializer such as `area: int32 = self.side * self.side` reads only the fields
above it and calls only the methods above it, and those methods may not use a
member that follows the field. Top-level values are also set in file order: top-level code that builds a class, or calls a
function, that reads a value declared further down finds it empty.

The default of a field runs once for each object. `items: list[int32] = []` gives
every object its own list; `items: list[int32] = SHARED` makes all of them hold
the list of the variable `SHARED`.

A constructor must set a field before anything can read it. This is `E0367`:

```sigil
class Label:
    pub text: string

    fn new(text: string):
        self.show()
        self.text = text

    pub fn show(self) -> None:
        print(self.text)
```

Call `show` after the assignment. Until every field has a value, `self` can only
set fields, read those that are set, and call methods that do no more than that;
it cannot be an argument or be stored. A field with an initializer and an `Option`
field have a value from the start. A subclass sets its fields after
`super(...)`, so a method that the parent constructor calls cannot use them
unless they have an initializer.

`Self` is a type name for the class that declares the method. A constructor
returns `Self` when no return type is written. It returns the new object, so
`return` in `new` has no value or is `return self`; any other value is `E0378`. To
choose or reuse an object, write a static method that returns it. `Self.kind()` calls a static method of the
same class, and `Self.price` reads a static field.

An object can be used as any of its bases, direct or not: as an argument, a
result, a field, or an `Option`. A base may be written through its module, as in
`class Sub(shapes.Box)`. When two bases declare a field with the same name, the
object has one field for both, and its type must be the same (`E0377`).

A method that redeclares an inherited name must say `override`; without it,
analysis rejects the class. `super.describe()` runs the next implementation in
the method resolution order, which must have a body: an abstract method there is
an error (`E0377`). In a constructor, `super(...)` runs the parent
constructor and must come first. With one parent, its arguments may be
positional; with several parents, name them, as in `super(a=a, b=b)`. All of them are
evaluated from left to right before a parent runs, as in any other call.
A `return` in a parent constructor ends only that constructor.
A class without `new` takes the values that the constructors of its parents
require and runs them: with `class Bird(Animal)` and `Animal.new(name)`, write
`Bird('kiwi')`.

```sigil
class Animal:
    pub name: string
    legs: int32 = 4

    fn new(name: string):
        self.name = name

    fn describe() -> string:
        return `{self.name} has {self.legs} legs`

    fn with_legs(legs: int32) -> Self:
        self.legs := legs
        return self

    pub static fn kind() -> string:
        return 'animal'

class Bird(Animal):
    fn new(name: string):
        super(name)
        self.legs := 2

    override fn describe() -> string:
        return `bird: {super.describe()}`

fn main() -> None:
    print(Bird('kiwi').describe())
    print(Animal('cat').with_legs(3).describe())
    print(Animal.kind())
```

This prints `bird: kiwi has 2 legs`, `cat has 3 legs`, and `animal`. `legs`
has an initializer, so the constructor changes it with `:=`; `=` only fills a
field that has no value yet. See
[`16-implicit-self-and-positional-super.sl`](../../examples/02-intermediate/16-implicit-self-and-positional-super.sl).

## Objects that refer to each other

An object is freed when nothing refers to it any more. When a parent holds its children and
each child holds its parent, neither is ever freed. Give one side a `Weak`, which refers to
an object and does not keep it alive:

```sigil
from std.language.weak import Weak

class Folder:
    pub parent: Weak[Folder] = Weak[Folder]()
    pub children: list[Folder] = []

    pub fn add(self, child: Folder) -> None:
        child.parent := Weak(self)
        self.children.append(child)
```

`folder.parent.get()` is the parent, or `None` when it is gone. `sigil lint` and
[`sigil test`](09-testing.md#objects-left-behind) help to find such objects. See [`std.language.weak`](../std/language/weak.md)
and [`11e-weak-references.sl`](../../examples/02-intermediate/11e-weak-references.sl).

## Modifiers

Members are private unless marked `pub`. `static` makes a member belong to the
class, `const` makes an attribute immutable, and `override` marks a method
that replaces an inherited one. Modifiers come in any order before the member,
each at most once: `pub static fn` and `static pub fn` are the same.
`override` applies only to methods and `const` only to attributes.

A constructor is always public: whoever can name a class can call its `new`,
with or without `pub`. To keep the making of objects inside a module, do not
export the class. Export a function that makes them:

```sigil
class Token:
    pub text: string

    fn new(text: string):
        self.text = text

export fn read_token(line: string) -> Token:
    return Token(line.trim())
```

Another module gets a `Token` from `read_token` and uses its public members, but
cannot write `Token(...)`.

A static field holds one value for the whole class. Read and write it through
the class name, also inside a method:

```sigil
class Ticket:
    pub static sold: int32 = 0
    pub static const price: int32 = 12

    fn new():
        Ticket.sold += 1

fn main() -> None:
    let first = Ticket()
    let second = Ticket()
    print(Ticket.sold * Ticket.price)
```

This prints `24`. A field without `static` belongs to an instance, so
`Ticket.name` is an error for it. Generic classes cannot have static fields.

[Previous: Pipes](03-pipes.md) | [Intermediate](README.md) | Next: [Modules](05-modules.md)

Designed in: [SEP-012: Classes](../../proposals/012-classes.md).
