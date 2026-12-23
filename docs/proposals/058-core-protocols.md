---
sep: 058
status: proposed
proposed: 2026-12-23
approved:
implemented:
superseded-by:
---

# Core Protocols

> **Status:** proposed. Design only; nothing on this page is implemented, except
> where [Current state](#current-state) says so.

## Overview

A small set of protocols connects the built-in functions and operators with the
types of a program. Each one has one method, and each built-in calls that method:

```sigil
class Version:
    pub major: int32
    pub minor: int32

    fn new(major: int32, minor: int32):
        self.major = major
        self.minor = minor

    pub fn to_string(self) -> string:
        return `{self.major}.{self.minor}`

    pub fn compare(self, other: Version) -> int32:
        if self.major != other.major:
            return self.major.compare(other.major)
        return self.minor.compare(other.minor)

fn main() -> None:
    let versions = [Version(2, 1), Version(1, 9)]
    versions.sort()                          # compare
    print(versions)                          # to_string: [1.9, 2.1]
    print(max(Version(1, 2), Version(1, 5))) # compare, to_string: 1.5
```

A class takes part by declaring the method. There is nothing to import, and no
`implements` ([SEP-017](017-protocols.md)). The built-in types take part too, so
one generic function works for all of them:

```sigil
fn largest[T: Comparable](values: list[T], first: T) -> T:
    let best = first
    for value in values:
        if value > best:
            best := value
    return best
```

## Motivation

Today each built-in has a rule of its own. For a class with the methods
`to_string`, `len`, and `iter`:

| Expression | Today |
|---|---|
| `` `{p}` `` | calls `to_string` |
| `len(p)` | calls `len` |
| `print(p)`, `print([p])`, `string(p)` | rejected |
| `p == q` | compares identity, and nothing can change it |
| `{p, q}`, a map key | identity |
| `p < q`, `items.sort()`, `max(p, q)` | rejected |
| `for x in p`, `iter(p)`, `x in p` | rejected |
| a copy of an object or a list | no way, except `[...items]` |

`Stringable` is the only core protocol, and `int32` does not conform to it, so
`fn show[T: Stringable](x: T)` refuses a number. Records compare and hash by
content but cannot be printed.

Python solves this with special methods (`__len__`, `__eq__`, `__lt__`,
`__iter__`), and Rust with traits (`Display`, `PartialEq`, `Ord`, `Hash`,
`Clone`, `IntoIterator`) and `derive`. Sigil takes the reach of the first, plain
method names, and the checks at compile time of the second.

## The protocols

| Protocol | Method | Used by |
|---|---|---|
| `Stringable` | `to_string(self) -> string` | `string(x)`, `print(x)`, `` `{x}` ``, printing a collection, `assert_eq` messages |
| `Sized` | `len(self) -> int64` | `len(x)` |
| `Equatable` | `equals(self, other: Self) -> bool` | `==`, `!=`, `list.contains`, `x in list`, `assert_eq` |
| `Hashable` | `hash(self) -> int64`, and `Equatable` | `hash(x)`, set elements, map keys |
| `Comparable` | `compare(self, other: Self) -> int32` | `<`, `<=`, `>`, `>=`, `min`, `max`, `list.sort` |
| `Iterable[T]` | `iter(self) -> Iterator[T]` | `for`, `iter(x)`, pipelines, `...x` in a list |
| `Container[T]` | `contains(self, value: T) -> bool` | `x in c` |
| `Cloneable` | `clone(self) -> Self` | `clone(x)` |

The built-in and the method are two names for one operation: `len(x)` and
`x.len()`, `clone(x)` and `x.clone()`, `string(x)` and `x.to_string()`. Two
built-ins are new: `hash` and `clone`.

`compare` returns a negative number, zero, or a positive number when `self`
comes before, equals, or comes after `other`. The built-in types have these
methods too, so `a.compare(b)` works for two numbers. Prefer it to `a - b`,
which can overflow.

The names are ordinary protocols. A program can use them as bounds and as types,
and extend them. A program that declares a protocol or class of the same name
hides the core one in its module.

### What each type has

| Type | Stringable | Equatable | Hashable | Comparable | Sized | Iterable | Container | Cloneable |
|---|---|---|---|---|---|---|---|---|
| integers, `byte`, `char`, `string` | yes | yes | yes | yes | `string` | `string` | `string` | yes |
| `bool` | yes | yes | yes | no | | | | yes |
| floats | yes | yes | yes | yes, see below | | | | yes |
| `complex` | yes | yes | yes | no | | | | yes |
| `list`, `array`, `set` | elements | elements | no | no | yes | yes | yes | elements |
| `map` | both | both | no | no | yes | entries | keys | both |
| tuples | elements | elements | elements | elements | yes | variadic | variadic | elements |
| `Option`, `Result` | contents | contents | contents | no | | | | contents |
| records, enums | fields | fields | fields | no | | | | yes |
| classes, by default | name | identity | identity | no | no | no | no | no |

"Elements", "fields", and so on mean: when every one of them has it. The
equality and hashing of built-in types are those of today.

- **Records** print as they are written: `Point { x: 1, y: 2 }`. They are
  immutable, so a clone is the same value.
- **`Option` and `Result`** print as `None`, the value, `Ok(1)`, and `Err(no)`.
- **A class prints its name** when it has no `to_string`, for example `Version`.
  Its fields may be private or lead back to itself, so they do not appear.
- **Floats** keep IEEE rules for operators: `nan < 1.0` and `nan == nan` are
  `false`. `compare` and `sort` need a total order, and put NaN last.

### Rules for a class

- `equals` without `hash` makes the class unusable as a set element or map key.
  That is an error with this explanation, as in Python. Two equal objects with
  different hashes would be lost in a set.
- `hash` without `equals` is an error at the class.
- `x is y` always compares identity. `!=` is always the opposite of `==`.
- `compare` should return zero exactly when `equals` is true. A class that
  declares only `compare` keeps identity for `==`; the linter reports it.
- An object used as a key must not change in a way that changes its hash. The
  compiler does not check this.
- A subclass inherits the methods and can override them. The method of the left
  operand decides.
- The methods may not perform user effects or block, because the runtime calls
  them in the middle of its own work. `to_string` keeps the exception that
  [SEP-005](005-strings.md) gives to interpolation.
- A method with one of these names and another signature stays an ordinary
  method. Using the built-in is then an error that shows the expected
  signature.

### Deriving

Most classes want the obvious version. `@derive` writes the methods from the
fields, in declaration order:

```sigil
@derive(Stringable, Equatable, Hashable, Comparable, Cloneable)
class Version:
    pub major: int32
    pub minor: int32

    fn new(major: int32, minor: int32):
        self.major = major
        self.minor = minor
```

It accepts these five names. Each field must have the protocol; otherwise the
error names the field. A method that the class declares wins over a derived one.
A derived `to_string` gives `Version { major: 1, minor: 2 }`, with every field,
because the author asked for it.

`@derive` is an attribute of the compiler, like `@repr(C)`
([SEP-038](038-ffi.md)), and nothing runs for it. On a record or an enum it adds
`Comparable`, the only one that they lack: field by field, and for an enum by
the order of its variants first.

### Cloning

`clone(x)` gives a value that shares nothing that can change. A list clones its
elements, and so do the other collections, so changing the copy never changes
the original. A type that cannot be cloned inside makes the call an error.
`[...items]` still makes a new list with the same elements.

### Generic code

Inside a function with a bound, the operators and built-ins of that protocol
work on `T`: `<` with `Comparable`, `==` with `Equatable`, `len(x)` with `Sized`,
`for` with `Iterable`. Each specialization uses the operation of its type, so
`largest[int32]` compares two integers directly and calls nothing.

As the type of a value (`let item: Stringable = ...`), a core protocol accepts
classes, as today, and records for the protocols that they have. Numbers and
collections as protocol values need boxing, and come later.

## What is not included

- **Arithmetic** (`+`, `*` on classes). Sigil has no user-defined arithmetic,
  and `+` never joins text. A protocol for vectors or money needs its own SEP.
- **Truth values.** A condition is a `bool`; `if items:` stays an error.
- **Default values** (`Default` in Rust). It needs static methods in protocols.
- **Closing resources** (`with` in Python, `Drop` in Rust). See
  [SEP-024](024-regions.md).
- **Index syntax.** Sigil reads with `get`, so there is nothing to connect.
- **Number conversion** (`int32(x)` of a class).
- **Two kinds of text** (`Display` and `Debug` in Rust, `str` and `repr` in
  Python). One is enough until a real need appears.

## Implementation

Half of this is Sigil and half is the compiler:

- The protocols are written in Sigil, in a module that every program sees
  without an import. Documentation and the editor read them like any other.
- The compiler knows which built-in or operator belongs to which method. It
  already does this for `len` and interpolation.
- The runtime keeps a table of operations for each type (retain, release,
  compare, hash, print), which collections use. For a class, the entries call
  the methods through its vtable. Sets, maps, `sort`, and `contains` then work
  without new code for each type.
- Derived methods are added to the class as source, as the constructor of a
  class without `new` is ([SEP-012](012-classes.md)).

`sort` becomes stable, so that elements that compare equal keep their order.

A program that uses none of this pays nothing. Operations on built-in types
generate the same code as today.

## Compatibility

- `print` of a record, class, `Option`, or `Result` compiles. It was an error.
- A class that already has a method `equals`, `hash`, `compare`, `contains`,
  `iter`, or `clone` with exactly the core signature changes: `==` calls
  `equals`, and so on. This is what its author most likely meant.
- `list.contains`, `in`, sets, and map keys follow the new `==` of a class.

## Current state

Implemented today: `Stringable` for classes in interpolation, `len(self)` in
`len(x)` and `T: Sized` as a user protocol, content equality and hashing of
records, iterators as the value of `iter`.

## Dependencies

- [SEP-017](017-protocols.md): protocols, bounds, and structural conformance.
- [SEP-021](021-generics.md): specialization of bounded code.
- [SEP-028](028-iterator-values-and-consumption.md): `Iterator[T]`.

Optional: [SEP-049](049-sum-types.md) for enums. It helps
[SEP-053](053-persistent-collections.md), whose collections become usable with
`==` and as keys, and [SEP-047](047-design-by-contract.md), whose contracts
compare values.

## Phasing

1. `Stringable` and `Sized` everywhere: `print`, `string`, records, `Option`,
   `Result`, and the built-in types as bounds.
2. `Equatable` and `Hashable`, with `hash(x)`.
3. `Comparable`: operators, `min`, `max`, stable `sort`, order of strings.
4. `Iterable` and `Container`.
5. `Cloneable`, `clone(x)`, and `@derive`.
6. The types of `std`, and enums when they exist.

## Alternatives considered

- **Special names** (`__len__`, `__eq__`). They cannot collide with ordinary
  methods, but read badly and hide that `x.len()` is a normal call.
- **An explicit `implements Comparable`.** It documents the intent, but
  [SEP-017](017-protocols.md) decided for structural conformance, and `len` and
  `to_string` already work that way.
- **A common base class** (`Object` in Java and Python). Rejected: every class
  would inherit methods that it does not want, and built-in types cannot have a
  base class.
- **Structural equality for classes by default.** Rejected: it changes existing
  programs, and objects with an identity (a file, a window) are not equal
  because their fields are.
- **`less_than` instead of `compare`**, as in Python's `sort`. One call of
  `compare` answers all six questions, and a wrong mix of `<` and `==` is
  harder to write.
- **An `Ordering` enum as the result of `compare`.** Clearer than a number, but
  it waits for [SEP-049](049-sum-types.md), and a number is what C and Java use.

## Open questions

- Should a class print its name by default, or should `print` require
  `to_string`?
- Is `Container` worth a protocol of its own, or should `in` accept any
  `contains`?
- Should `compare` return an `Ordering` once enums exist?
- Should `sort` accept a function (`items.sort(by=...)`) in the same change?

## Status

Proposed. See [Current state](#current-state).

## See also

- [Protocols](017-protocols.md)
- [Built-in functions](008-builtins.md)
- [Classes](012-classes.md)
- [Records](016-records.md)
- [Collections](009-collections.md)
- [SEP index](README.md#sep-index)
