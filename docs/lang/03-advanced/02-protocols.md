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

Four protocols need no declaration and no import:

| Protocol | Requires | Used by |
|---|---|---|
| `Stringable` | `to_string(self) -> string` | `print(x)`, `string(x)`, `` `{x}` `` |
| `Sized` | `len(self) -> int64` | `len(x)` |
| `Equatable` | `equals(self, other: Self) -> bool` | `==`, `!=`, `in`, `contains`, `assert_eq` |
| `Hashable` | `hash(self) -> int64`, and `equals` | `hash(x)`, set elements, map keys |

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
type that can be a map key is `Hashable`. In a bound, the built-in types also satisfy
a protocol of your own that asks only for these methods.

A parameter of the protocol itself, `value: Stringable`, takes an object or a
record. A number or a collection is only accepted through a bound:
`[T: Stringable]`.

A program can declare its own `Stringable`, `Sized`, `Equatable`, or `Hashable`, which
then hides this one.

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
  `remove`, `assert_eq`, and inside lists, tuples, records, enums, and `Option`.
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
