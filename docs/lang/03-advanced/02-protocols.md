# Protocols

**Status: implemented.** See [SEP-017](../../proposals/017-protocols.md).

Protocols describe required behavior without prescribing storage. A type can
provide a protocol witness by implementing its required methods and declaring
its required fields. Generic
protocols may have associated types and separate specializations.

```sigil
protocol Display:
    fn display(self) -> string:
        ...

fn show[T: Display](value: T) -> string:
    return value.display()
```

## Extending protocols

A protocol can extend others. It then requires their members as well as its own:

```sigil
protocol Named:
    fn name(self) -> string

protocol Priced:
    fn cents(self) -> int64

protocol Product(Named, Priced):
    fn stock(self) -> int32
```

A `Product` is accepted where a `Named` or a `Priced` is expected. When it only
joins its parents, the body is `pass`.

To ask for several protocols in one place, no new name is needed. Join them with
`&` in the bound:

```sigil
fn tag[T: Named & Priced](item: T) -> string:
    return `{item.name()}: {item.cents()}`
```

## Static requirements

A `static fn` in a protocol is called on the type. Generic code uses it to create
values:

```sigil
protocol Empty:
    static fn empty() -> Self

fn first_or_empty[T: Empty](items: list[T]) -> T:
    if len(items) == 0:
        return T.empty()
    return items.get(0)
```

Such a protocol is only a bound. `let item: Empty = ...` is an error, because a
value cannot tell which type to call `empty` on.

[`16d-protocol-parents.sl`](../../examples/03-advanced/16d-protocol-parents.sl)
shows all three.

## Protocols that every program has

These protocols need no declaration and no import:

| Protocol | Requires | Used by |
|---|---|---|
| `Stringable` | `to_string(self) -> string` | `print(x)`, `string(x)`, `` `{x}` `` |
| `Sized` | `len(self) -> int64` | `len(x)` |
| `Equatable` | `equals(self, other: Self) -> bool` | `==`, `!=`, `in`, `contains`, `assert a == b` |
| `Hashable` | `hash(self) -> int64`, and `equals` | `hash(x)`, set elements, map keys |
| `Comparable` | `compare(self, other: Self) -> int32` | `<`, `<=`, `>`, `>=`, `min`, `max`, `list.sort` |
| `Cloneable` | `clone(self) -> Self` | `clone(x)` |
| `Addable` | `add(self, other: Self) -> Self` | `+`, `+=` |
| `Subtractable` | `subtract(self, other: Self) -> Self` | `-`, `-=` |
| `Multipliable` | `multiply(self, other: Self) -> Self` | `*`, `*=` |
| `Divisible` | `divide(self, other: Self) -> Self` | `/`, `/=` |
| `Negatable` | `negate(self) -> Self` | the prefix `-` |
| `Default` | `static default() -> Self` | `T.default()` |
| `Parsable` | `static parse(text: string) -> Result[Self, string]` | `T.parse(text)` |
| `Bounded` | `static lowest() -> Self`, `static highest() -> Self` | `T.lowest()`, `T.highest()` |
| `Error` | the field `message: string` | `Result[T, Error]` |
| `Closeable[E]` | `close(self) -> Result[None, E] & {Blocking}` | generic code |
| `Iterable[T]` | `iter(self) -> Iterator[T]` | `for`, `iter(x)`, pipelines, `[...x]` |
| `Reversible[T]` | `reversed(self) -> Iterator[T]` | `reversed(x)` |
| `Container[T]` | `contains(self, value: T) -> bool` | `value in x` |
| `Indexable[T]` | `get(self, index: int64) -> T` | generic code |
| `Collection[T]` | `Sized`, `Iterable[T]`, and `Container[T]` | generic code |
| `Sequence[T]` | `Collection[T]`, `Reversible[T]`, and `Indexable[T]` | generic code |

The built-in types conform to them, so one generic function takes numbers,
collections, records, and classes:

```sigil
fn describe[T: Stringable & Sized](value: T) -> string:
    return `{value} has {len(value)}`

fn main() -> None:
    print(describe('abc'))   # abc has 3
    print(describe([1, 2]))  # [1, 2] has 2
```

Every type with a text is `Stringable`. Strings, arrays, lists, sets, maps, and
tuples are `Sized`. Every type with `==` is `Equatable`, except functions, and every
type that can be a map key is `Hashable`. Numbers except `complex`, characters,
strings, and tuples of them are `Comparable`. Every type is `Cloneable` except classes
without a `clone`, functions, iterators, tasks, and handles. [Arithmetic](#arithmetic) lists the
numbers and matrices with an operator. [Iteration](#iteration) lists the types of
the others. In a bound, the built-in types also satisfy
a protocol of your own that asks only for these methods.

In a generic function, a type parameter has what its bound requires, and so has a type
that holds it. With `[T: Stringable]`, a `list[T]` or an `Option[T]` goes to a function
that asks for `Stringable`. Without a bound it does not.

A parameter of the protocol itself, `value: Stringable`, takes an object or a
record. A number or a collection is only accepted through a bound:
`[T: Stringable]`.

A program can declare its own protocol with one of these names, which then hides
this one.

[`16e-text-of-values.sl`](../../examples/03-advanced/16e-text-of-values.sl) uses
both.

## Equality and hashing

Two objects are equal when they are the same object. A class changes that with
`equals`, and `hash` lets its objects be set elements and map keys:

```sigil
class Money:
    pub cents: int64

    pub fn new(cents: int64):
        self.cents = cents

    pub fn equals(self, other: Self) -> bool:
        return self.cents == other.cents

    pub fn hash(self) -> int64:
        return hash(self.cents)

fn main() -> None:
    print(Money(5) == Money(5))          # true
    print(Money(5) in [Money(5)])        # true
    print({Money(5), Money(5)}.len())    # 1
```

- `equals` works everywhere values are compared: in `==`, `!=`, `in`, `contains`,
  `remove`, `assert a == b`, and inside lists, tuples, records, enums, and `Option`.
- `is` still asks whether two names hold the same object.
- Equal objects must have equal hashes. A class with `equals` and no `hash` cannot be
  a key, and a `hash` without `equals` is an error. Declare `hash` in the class that
  first declares `equals`, not in a subclass of it.
- Do not change an object that is a key in a way that changes its hash. The
  compiler does not check it, and the entry would no longer be found.
- A subclass keeps the methods of its base class, so both kinds can be equal. When a
  subclass is the first to declare `equals`, its objects never equal those of the
  base class. When both have it, the left object decides.
- To replace an inherited `equals`, name the base class:
  `pub override fn equals(self, other: Money) -> bool`.
- Neither method can perform an effect or block. A method with another signature, such
  as `equals(self, other: Self, exact: bool)`, is an ordinary method that `==` does
  not use.
- `equals` and `hash` cannot change the collection that is calling them. The program
  stops with `cannot change a list while a method of its elements runs`. Copying a set
  or a map into a tuple or a record runs them too.

[`16f-equality-and-hashing.sl`](../../examples/03-advanced/16f-equality-and-hashing.sl)
shows them with sets, maps, and generic code.

## Order

A class gives its objects an order with `compare`. The result is negative when
`self` comes before `other`, zero when they have the same place, and positive when
`self` comes after:

```sigil
class Version:
    pub major: int32
    pub minor: int32

    pub fn new(major: int32, minor: int32):
        self.major = major
        self.minor = minor

    pub fn compare(self, other: Self) -> int32:
        if self.major != other.major:
            return self.major.compare(other.major)
        return self.minor.compare(other.minor)

fn main() -> None:
    let versions = [Version(1, 10), Version(1, 2)]
    versions.sort()
    print(versions.get(0).minor)                       # 2
    print(Version(1, 2) < Version(1, 10))              # true
    print(max(Version(1, 2), Version(1, 5)).minor)     # 5
```

- `<`, `<=`, `>`, `>=`, `min`, `max`, and `list.sort` use it. `==` does not: declare
  `equals` too, so that it is true exactly when `compare` gives zero.
- Numbers, characters, and strings have the method too. Prefer `a.compare(b)` to
  `a - b`, which can overflow.
- Two tuples compare part by part, and the first parts that differ decide:
  `(1, 'b') < (1, 'c')`. A longer variadic tuple comes after its own beginning.
- `sort` keeps elements with the same place in the order they had, and `min` and `max`
  give the first of two such values.
- A floating-point NaN is not less than, equal to, or greater than any number. In
  `compare`, in `sort`, and inside a tuple it comes after all numbers.
- Both operands have one type. Two values of a protocol can have different types, so
  `<` does not compare them; use a bound, `[T: Comparable]`.
- A subclass keeps the method, and the left object decides. To replace it, name the
  base class: `pub override fn compare(self, other: Version) -> int32`.
- `compare` cannot perform an effect, block, or change the list that `sort` is sorting.

[`16g-comparable.sl`](../../examples/03-advanced/16g-comparable.sl) sorts objects and
tuples, and finds the largest value of any type with an order.

## Arithmetic

`+` calls the method `add` of the left object, `-` calls `subtract`, `*` calls `multiply`,
`/` calls `divide`, and the prefix `-` calls `negate`:

```sigil
class Money:
    pub cents: int64

    pub fn new(cents: int64):
        self.cents = cents

    pub fn add(self, other: Money) -> Money:
        return Money(self.cents + other.cents)

@derive(Addable, Negatable)
record Vector:
    x: float64
    y: float64

fn total[T: Addable](first: T, rest: list[T]) -> T:
    let sum = first
    for value in rest:
        sum += value
    return sum

fn main() -> None:
    print((Money(2) + Money(3)).cents)                       # 5
    print(-Vector { x: 1.5, y: 2.0 })                        # Vector { x: -1.5, y: -2 }
    print(total(Money(1), [Money(2), Money(3)]).cents)       # 6
    print(total(1, [2, 3]))                                  # 6
```

- Both operands and the result have one type. For another type, write a method with a
  name: `price.times(3)`.
- `a += b` is `a := a.add(b)`, a new object. Another variable with the old object keeps it.
  A `linear` or `affine` variable cannot be the target.
- An inherited method gives what its signature says: the sum of two objects of a subclass
  of `Money` is a `Money`.
- `@derive` writes `add`, `subtract`, and `negate` for a class or a record, from the same
  operation on each field. The result must meet the conditions of refined fields and the
  invariants of a record, or the program stops. You write `multiply` and `divide` yourself.
- Numbers have the methods, too, and are `Addable`, `Subtractable`, and `Multipliable`.
  Floats and `complex` are `Divisible`; integers are not, because `7 / 2` is a float. All
  but `byte` are `Negatable`. The result has the type of the operands, also for two `byte`
  values, and stops the program when it does not fit.
- A matrix is `Addable`, `Subtractable`, and `Multipliable`, element by element, and one of
  floats is `Divisible`.
- Text, collections, and refinements have none of these protocols.
- The methods can perform effects, which the function with the operator then has.
- `%`, `**`, `//`, and the bit operators have no method.

[`16j-arithmetic-protocols.sl`](../../examples/03-advanced/16j-arithmetic-protocols.sl) adds
money, vectors, and matrices with one function.

## Values that a type creates

Three protocols have `static` methods, which you call on the type:

```sigil
type Port = int32 where value > 0

fn sum[T: Addable & Default](values: list[T]) -> T:
    let total = T.default()
    for value in values:
        total += value
    return total

fn main() -> None:
    print(sum[int32]([]))              # 0
    print(int32.parse('12'))           # Ok(12)
    print(int32.parse('x1'))           # Err(cannot parse 'x1' as int32)
    print(Port.parse('0'))             # Err(Port requires value > 0)
    print(byte.highest())              # 255
    print(list[string].default())      # []
```

`sum[int32]([])` names the type, because the arguments do not give it.

| Type | `default()` | `parse(text)` | `lowest()`, `highest()` |
|---|---|---|---|
| integers, `byte` | `0` | yes | the ends of the range |
| floats | `0` | yes | `-inf`, `inf` |
| `complex` | `0` | as `print` writes it: `1+2i` | |
| `bool` | `false` | `true` or `false` only | |
| `char` | U+0000 | one character | U+0000, U+10FFFF |
| `string` | `''` | the text itself | |
| `list`, `set`, `map` | empty | | |
| `Option` | `None` | | |
| tuples, fixed arrays | the defaults of the elements | | |
| refinements | that of the base, when it is valid | the base, then the condition | |
| records, classes | with `@derive(Default)` | | |

- `parse` accepts what the conversion accepts, `int32(text)` for example, and gives an `Err`
  where the conversion stops the program. `bool.parse` is stricter: `bool('1')` is `true`,
  and `bool.parse('1')` is an `Err`.
- `Port` has no default, because `0` is not valid for it. `Result`, enums, unions, matrices,
  and ranges have none.
- `@derive(Default)` gives each field the default of its declaration, or else that of its
  type. It does not call `new`. The invariants of a record are checked.
- A class has the methods when it declares them, for example `static fn default() -> Self`.
  A subclass inherits a method that makes an object of the base class, so the subclass is no
  `Default`, and cannot derive it again.
- A refinement can be the type argument for `Default` when it has a default. It cannot be
  one for `Parsable` or `Bounded`: call `Port.parse(text)` where you know the type.

[`16k-default-parse-bounds.sl`](../../examples/03-advanced/16k-default-parse-bounds.sl) reads
prices and settings with these methods.

## Errors and resources

`Error` is the protocol of everything with a `message: string`: your records, your classes,
and the errors of `std`. A function that can fail in several ways returns
`Result[T, Error]`, and `try` converts each error to it:

```sigil
import std.files.fs as fs
from std.files.io import IoError

record SizeError:
    message: string
    found: int32

fn parse_size(text: string) -> Result[int32, SizeError]:
    if text.len() > 3:
        return Err(SizeError { message: 'the size is too large', found: int32(text.len()) })
    return Ok(int32(text.len()))

fn load(path: string) -> Result[int32, Error]:
    let text = try fs.read_text(path)     # IoError
    return Ok(try parse_size(text))       # SizeError

fn describe(error: Error) -> string:
    if error is IoError:
        return `check the path: {error.reason}`
    return match error:
        SizeError { found } => `{found} digits`
        _ => error.message

fn main() -> Result[None, Error]:
    print(try load('size.txt'))
    return Ok(None)
```

- `is`, `is not`, and the type and record patterns of `match` find the type of the value
  again. They work on a value of every protocol, not only of `Error`. The type must conform
  to the protocol, and `match` needs a `_`, because any type can come.
- An object also has the type of its base classes: test for the subclass first.
- A generic type needs its arguments: `error is Box[int32]`, or the pattern
  `Box { value }: Box[int32]`.
- An enum is no `Error`. Put it in a field of a record, `reason: Reason`, and match on
  `SizeError { reason: Reason.Missing }`.
- When `main` returns an `Err`, the program prints `error: ` and the message on stderr and
  ends with status 1.
- When the callers have to handle every kind of error, use a
  [`Union`](../02-intermediate/07-match.md#match-a-union-member) of the errors. Its `match` is exhaustive.

`Closeable[E]` is for generic code that ends the use of a value. A `File` has it, with the
error `IoError`. Nothing closes a value by itself.

```sigil
fn finish[E: Error, C: Closeable[E]](resource: C) -> string:
    return match resource.close():
        Ok(_) => 'closed'
        Err(error) => error.message
```

[`16l-errors-of-several-types.sl`](../../examples/03-advanced/16l-errors-of-several-types.sl)
loads a setting that can fail with three types of error.

## Copies

`clone(x)` gives a value that shares nothing that can change. A collection clones its
elements, and an object is copied by the method `clone` of its class:

```sigil
class Folder:
    pub name: string
    pub files: list[string] = []

    pub fn new(name: string):
        self.name = name

    pub fn clone(self) -> Folder:
        let copy = Folder(self.name)
        copy.files := clone(self.files)
        return copy

fn main() -> None:
    let folders = [Folder('home')]
    let copy = clone(folders)
    copy.get(0).files.append('notes')
    print(folders.get(0).files.len())   # 0
```

- `x.clone()` is the same. `[...items]` makes a new list with the same objects.
- Numbers, strings, tuples, records, and enums cannot change, so each is its own clone.
  A list from a record is frozen, and its clone can change.
- A class without the method, a function, an iterator, a task, a junction, or a file has no
  copy. `clone` of one, or of a value that holds one, is an error.
- A class whose base class has a `clone` needs its own: `pub override fn clone(self) -> Home`.
  It returns its own class, also when the program sees the object as the base class.
- An object that leads back to itself needs a `clone` that leaves the link out. A derived
  one does not end, and the stack overflows.
- `clone` cannot perform an effect or block. A `linear` or `affine` variable cannot be
  cloned.

## Derived methods

`@derive` writes these methods from the fields of a class:

```sigil
@derive(Stringable, Equatable, Hashable, Comparable, Cloneable)
class Version:
    pub major: int32
    pub minor: int32

    pub fn new(major: int32, minor: int32):
        self.major = major
        self.minor = minor

fn main() -> None:
    print(Version(1, 2))                    # Version { major: 1, minor: 2 }
    print(Version(1, 2) == Version(1, 2))   # true
    print(Version(1, 2) < Version(1, 10))   # true
```

- Every field counts, private ones too, but no static field. The fields of the base class
  come first, then those of the class from top to bottom. The first fields that differ
  decide the order.
- A field without the protocol is an error at the field.
- A method that the class declares stays. `Hashable` writes `equals` too; a class with its own
  `equals` writes its own `hash`.
- A subclass can derive `Stringable` and `Cloneable` again. It inherits the other methods,
  which compare the fields of the base class.
- `Box[T]` has a derived method for each `T` that has the protocol: `Box[int32]` has an
  order, and `Box[list[int32]]` has none.
- `Addable`, `Subtractable`, and `Negatable` can be derived too; see [Arithmetic](#arithmetic).
  So can `Default`; see [Values that a type creates](#values-that-a-type-creates).
- A record and an enum have the other protocols already, and derive only `Comparable`. A
  record also derives arithmetic and `Default`. An enum orders its variants as it declares them, then
  compares their fields.
- A record can also derive `FromJson` and `ToJson` of [`std.formats.json`](../std/formats/json.md#records), once
  the file imports them.
- `@derive` stands once before a class, record, or enum of a module, with any decorators.

[`16i-clone-and-derive.sl`](../../examples/03-advanced/16i-clone-and-derive.sl) uses both.

## Iteration

A class works in a loop when it has `iter`. The method returns an iterator: write a
[generator](../04-expert/08-generators.md), or return the iterator of a collection:

```sigil
class Shelf:
    books: list[string]

    pub fn new(books: list[string]):
        self.books = books

    pub fn iter(self) -> Iterator[string]:
        yield from self.books

    pub fn contains(self, value: string) -> bool:
        return value in self.books

fn main() -> Result[None, PipelineError]:
    let shelf = Shelf(['Dune', 'Emma'])
    for book in shelf:
        print(book)
    print(['Index', ...shelf])                                   # [Index, Dune, Emma]
    print(try (shelf |> filter(lambda b => b != 'Emma') |> to_list()))  # [Dune]
    print('Emma' in shelf)                                       # true
    return Ok(None)
```

- A loop over an object can fail, like every
  [loop over an iterator](../04-expert/07-iterators.md), so the function returns
  `Result[..., PipelineError]` or `Result[..., Error]`. The same holds for `[...shelf]`. A loop over a list or
  another built-in collection cannot fail and does not need it.
- When the loop ends early, the iterator is released, and the `finally` blocks of a
  generator run.
- `iter` can perform effects, and the loop then performs them. `contains` cannot when
  `in` calls it.
- `in` needs `contains`. It does not search with `iter`.
- `reversed(x)` calls the method `reversed`. For a list, an array, a `tuple[T, ...]`, a
  string, or a range it reads from the end and copies nothing.

A bound takes the built-in types too, and the call does not name the element type:

```sigil
fn count[E, T: Iterable[E]](values: T) -> Result[int32, PipelineError]:
    let total = 0
    for value in values:
        total := total + 1
    return Ok(total)

fn main() -> Result[None, PipelineError]:
    print(try count([1, 2, 3]))       # 3
    print(try count('abc'))           # 3
    return Ok(None)
```

| Type | `Iterable` | `Reversible` | `Container` | `Indexable` | Together |
|---|---|---|---|---|---|
| `list[T]`, `array[T, N]`, `tuple[T, ...]` | `T` | `T` | `T` | `T` | `Sequence[T]` |
| `set[T]` | `T` | | `T` | | `Collection[T]` |
| `map[K, V]` | `Entry[K, V]` | | `K` | | |
| `string` | `char` | `char` | `string` | | |
| ranges | the integer | the integer | | | |
| `Iterator[T]` | `T` | | | | |

When `iter` gives entries, a `for` over the object gives the key, or `for key, value in shelf` the
key and the value, as for a `map`. `for entry in shelf.iter()` gives the entries.

[`16h-iterable.sl`](../../examples/03-advanced/16h-iterable.sl) shows all of them.

## Writing a requirement

A required method is a signature. It may also end with a colon and a block of
only `...` or `pass`, which means the same: `fn display(self) -> string` and

```sigil
protocol Display:
    fn display(self) -> string:
        ...
```

The complete rules for witness lookup and dynamic dispatch are exercised by
[`16-protocols.sl`](../../examples/03-advanced/16-protocols.sl) and
[`16b-generic-protocol-specializations.sl`](../../examples/03-advanced/16b-generic-protocol-specializations.sl).

## Rules

- A protocol can be used above its declaration, like a function or a class.
- A protocol lists methods, fields, or both. A required field, such as
  `name: string`, is satisfied by a class or record that declares a field with
  that name and type. The protocol does not add the field to the value.
- A record has no methods of its own, so it conforms to protocols that require
  fields, `to_string(self) -> string`, or both. Through such a protocol value, a
  record field can be read; assigning to it stops the program with a trap. A
  class field can be read and assigned.
  [`15b-generic-records-as-protocol-values.sl`](../../examples/03-advanced/15b-generic-records-as-protocol-values.sl)
  shows a field-only protocol, and [Row types](07-row-types.md) write one
  inline.
- Two parents that require the same name must agree on it. A cycle of parents is
  an error.
- A generic bound such as `T: Display` lets a function call the required
  operations on `T`. A value of type `Display` satisfies it too, unless a method
  takes another `Self` or the protocol has associated types.
- A protocol value can use a generic record or class as its witness when the
  required members match.
- Associated types and specialized witnesses are distinct per concrete type;
  see the second corpus example for that case.
- A collection literal can mix classes when its declared element type is a
  protocol: `let items: list[Display] = [Box(1), Tag('z')]` checks each class
  against `Display`. The same holds for sets, map values, arrays, arguments and
  return values.
- A record or class converts to `Option[P]` for a protocol `P` the same way it
  converts to `P`: `let found: Option[Display] = Box(1)`.
- `==` on two protocol values compares records by content, and classes by
  identity or with their `equals`. A record and a class are never equal. Sets, map keys and `in` use
  the same rule, so equal records count once.
- Membership works the same way in every form. `x in items` and
  `items.contains(x)` accept a protocol value, or a record or class that
  satisfies the element protocol, for lists, sets, arrays and map keys.
- A protocol cannot be a `Union` member: `Union[Display, int32]` is rejected.
  Use the record or class types themselves as members.

[Previous: Records](01-records.md) | [Advanced](README.md) | Next: [Result](03-result.md)

Designed in: [SEP-017: Protocols](../../proposals/017-protocols.md), [SEP-058: Core Protocols](../../proposals/058-core-protocols.md).
