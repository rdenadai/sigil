---
sep: 058
status: implemented
proposed: 2026-12-23
approved: 2026-12-23
implemented: 2026-12-24
superseded-by:
categories: [type-system]
depends-on: [017, 021]
related: [014, 028, 053]
---

# Core Protocols

> **Status:** implemented. All phases of the [phasing](#phasing) are done. What stays open
> is in [Known limits](#known-limits).

**Guide:** [Protocols](../lang/03-advanced/02-protocols.md#extending-protocols). **Example:** [`16d-protocol-parents.sl`](../examples/03-advanced/16d-protocol-parents.sl), [`16e-text-of-values.sl`](../examples/03-advanced/16e-text-of-values.sl), [`16f-equality-and-hashing.sl`](../examples/03-advanced/16f-equality-and-hashing.sl), [`16g-comparable.sl`](../examples/03-advanced/16g-comparable.sl), [`16h-iterable.sl`](../examples/03-advanced/16h-iterable.sl), [`16i-clone-and-derive.sl`](../examples/03-advanced/16i-clone-and-derive.sl), [`16j-arithmetic-protocols.sl`](../examples/03-advanced/16j-arithmetic-protocols.sl), [`16k-default-parse-bounds.sl`](../examples/03-advanced/16k-default-parse-bounds.sl), [`16l-errors-of-several-types.sl`](../examples/03-advanced/16l-errors-of-several-types.sl).

## Overview

A small set of protocols connects the built-in functions and operators with the
types of a program. Each one has one method, and each built-in calls that method.
They cover text, equality, order, hashing, copies, collections, arithmetic,
resources, errors, and values that a type creates by itself:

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

### Other languages

| Purpose | Python | Rust | Java | Go | Ruby | OCaml | Swift |
|---|---|---|---|---|---|---|---|
| Text | `__str__` | `Display` | `toString` | `Stringer` | `to_s` | `to_string` | `CustomStringConvertible` |
| Equality | `__eq__` | `PartialEq` | `equals` | built in | `==` | `equal` | `Equatable` |
| Hash | `__hash__` | `Hash` | `hashCode` | built in | `hash` | `HashedType` | `Hashable` |
| Order | `__lt__` | `Ord` | `Comparable` | `cmp.Compare` | `<=>` | `OrderedType` | `Comparable` |
| Copy | `__copy__` | `Clone` | `Cloneable` | none | `clone` | none | `NSCopying` |
| Length | `__len__` | `ExactSizeIterator` | `size` | built in | `size` | `length` | `count` |
| Iteration | `__iter__` | `IntoIterator` | `Iterable` | `iter.Seq` | `each` | `to_seq` | `Sequence` |
| Membership | `__contains__` | none | `contains` | none | `include?` | `mem` | `contains` |
| Reverse | `__reversed__` | `DoubleEndedIterator` | `reversed` | none | `reverse_each` | none | `BidirectionalCollection` |
| Arithmetic | `__add__` | `Add` | none | none | `+` | none | `AdditiveArithmetic` |
| Default value | none | `Default` | none | zero value | none | none | `init()` |
| From text | none | `FromStr` | none | `TextUnmarshaler` | none | `of_string` | `LosslessStringConvertible` |
| Close | `__exit__` | `Drop` | `AutoCloseable` | `io.Closer` | `close` | none | `deinit` |
| Error | `Exception` | `Error` | `Throwable` | `error` | `Exception` | `exn` | `Error` |

Three lessons are used here. Python and Ruby show that one method should serve
every built-in that needs it. Rust and Swift check it at compile time and write
the obvious version for the author (`derive`). Go and OCaml need no declaration
of intent: having the methods is enough.

## The protocols

### Values

| Protocol | Method | Used by |
|---|---|---|
| `Stringable` | `to_string(self) -> string` | `string(x)`, `print(x)`, `` `{x}` ``, printing a collection, `assert` reports |
| `Equatable` | `equals(self, other: Self) -> bool` | `==`, `!=`, `list.contains`, `x in list`, `assert a == b` |
| `Hashable` | `hash(self) -> int64`, and `Equatable` | `hash(x)`, set elements, map keys |
| `Comparable` | `compare(self, other: Self) -> int32` | `<`, `<=`, `>`, `>=`, `min`, `max`, `list.sort` |
| `Cloneable` | `clone(self) -> Self` | `clone(x)` |

The built-in and the method are two names for one operation: `len(x)` and
`x.len()`, `clone(x)` and `x.clone()`, `string(x)` and `x.to_string()`. The new
built-ins are `hash`, `clone`, and `reversed`.

`compare` returns a negative number, zero, or a positive number when `self`
comes before, equals, or comes after `other`. The built-in types have these
methods too, so `a.compare(b)` works for two numbers. Prefer it to `a - b`,
which can overflow.

### Collections

| Protocol | Method | Used by |
|---|---|---|
| `Sized` | `len(self) -> int64` | `len(x)` |
| `Iterable[T]` | `iter(self) -> Iterator[T]` | `for`, `iter(x)`, pipelines, `...x` in a list |
| `Reversible[T]` | `reversed(self) -> Iterator[T]` | `reversed(x)` |
| `Container[T]` | `contains(self, value: T) -> bool` | `x in c` |
| `Indexable[T]` | `get(self, index: int64) -> T` | generic code; Sigil has no index syntax |
| `Collection[T]` | `Sized`, `Iterable[T]`, and `Container[T]` | generic code |
| `Sequence[T]` | `Collection[T]`, `Reversible[T]`, and `Indexable[T]` | generic code |

`Iterable` alone gives a class every pipeline stage: `items |> filter(...)`,
`transform`, `reduce`, `to_list`. A class does not need methods for them.
[Iteration](#iteration) has the rules.

### Arithmetic

| Protocol | Method | Used by |
|---|---|---|
| `Addable` | `add(self, other: Self) -> Self` | `a + b`, `a += b` |
| `Subtractable` | `subtract(self, other: Self) -> Self` | `a - b`, `a -= b` |
| `Multipliable` | `multiply(self, other: Self) -> Self` | `a * b`, `a *= b` |
| `Divisible` | `divide(self, other: Self) -> Self` | `a / b`, `a /= b` |
| `Negatable` | `negate(self) -> Self` | `-a` |

They exist for values that are numbers in spirit: money, vectors, matrices,
durations. Both operands and the result have one type. `price * 3` needs a method
with a name, such as `price.times(3)`, because an operator with two types makes
it hard to see what an expression gives.

```sigil
class Money:
    pub cents: int64

    fn new(cents: int64):
        self.cents = cents

    pub fn add(self, other: Money) -> Money:
        return Money(self.cents + other.cents)

fn total[T: Addable](first: T, rest: list[T]) -> T:
    let sum = first
    for value in rest:
        sum += value
    return sum
```

- **The operator is the call.** `a + b` is `a.add(b)`: the left operand is evaluated
  first, an override of a subclass runs, and contracts and effects are those of the
  method. The type of the expression is what the signature of the method returns. A
  subclass that inherits `add` from `Money` therefore gives a `Money`.
- **`a += b` is `a := a.add(b)`**, a new object. Other variables that hold the old one
  do not see a change. The target is evaluated once. A `const` target is an error
  (E0366), and so is a `linear` or `affine` one (E0395).
- **The method may perform effects**, which then belong to the function that uses the
  operator, as for `iter`. `@finishes` is an error at the declaration (E0411).
- **The result of a built-in type has that type.** Inside generic code, and as
  `x.add(y)`, two `byte` values give a `byte`, and a result that does not fit traps as
  `+` does. Outside generic code `+` on two `byte` values still gives an `int32`.
- **A `Matrix` has the protocols of the operators that
  [SEP-059](059-numeric-matrices.md) gives it**: `Addable`, `Subtractable`, and
  `Multipliable`, which is elementwise, for every numeric element, and `Divisible` when
  the elements are floats. Different shapes trap.
- **On a junction**, the operator applies to each member, as it does for numbers.
- **Two protocol values have no arithmetic**, because their objects can have different
  types. A record meets these protocols only as a bound, and cannot become a value of
  one (E0305). `a.add(b)` works on them and traps then, as every `Self` argument does.

**Text and collections never have `Addable`.** `+` does not join strings or lists,
and a class that declares `add` for joining is misusing it. An integer is not
`Divisible`, because `7 / 2` is a float. A refinement such as `Percent` has none of the
five: the sum of two values can break its condition, so it takes part as its base type.
A type argument that would be `Percent`, as for `total` of a `list[Percent]`, is an error
that says so (E0304).

| Type | Addable, Subtractable, Multipliable | Divisible | Negatable |
|---|---|---|---|
| `int8`, `int32`, `int64` | yes | no | yes |
| `byte` | yes | no | no |
| floats, `complex` | yes | yes | yes |
| `Matrix` of integers | yes | no | no |
| `Matrix` of floats | yes | yes | no |
| records | `Addable` and `Subtractable` with `@derive` | no | with `@derive` |
| classes | with the method | with the method | with the method |
| all others | no | no | no |

### Resources and errors

| Protocol | Members | Used by |
|---|---|---|
| `Closeable[E]` | `close(self) -> Result[None, E] & {Blocking}` | generic code; `File` has it |
| `Error` | the field `message: string` | `Result[T, Error]`, generic code; the errors of `std` have it |

**`Closeable`** allows a `close` that blocks, as `File.close` does. A `close` that does not
block conforms too, and a call through the protocol counts as one that can block. A `close`
with another result does not conform. `std.files.io` keeps its own `Reader` and `Writer`
([SEP-056](056-files-and-io-buffers.md)), and nothing closes a value by itself: a statement
for that belongs to [SEP-024](024-regions.md).

**`Error`** asks for a field, so records conform, and classes with a public `message`. An
enum does not: only a `match` reads the fields of its variants. A record holds the enum
instead:

```sigil
enum Reason:
    NotFound
    Denied { user: string }

record LoadError:
    message: string
    reason: Reason
```

A function that can fail in several ways returns `Result[T, Error]`:

```sigil
fn load(path: string) -> Result[int32, Error]:
    let text = try fs.read_text(path)                # an IoError becomes an Error
    if text == '':
        return Err(LoadError { message: 'empty', reason: Reason.NotFound })
    return Ok(try parse_size(text))                  # and so does the error of parse_size
```

`try` converts the error of the called function to the error type of the function around it
when that is a protocol, by the rules of `return Err(...)`. The other direction needs a test,
because an `Error` can hold any type:

```sigil
fn describe(error: Error) -> string:
    if error is IoError:
        return `io: {error.reason}`
    return match error:
        LoadError { reason: Reason.Denied { user } } => `{user} may not`
        found: LoadError => found.message
        _ => error.message
```

- `is` and the type and record patterns of `match` work on every protocol value, not only on
  an `Error` ([SEP-017](017-protocols.md#type-tests)).
- `main` can return `Result[None, Error]`. An `Err` prints `error: ` and the message on
  stderr, and the status is 1.
- An `Error` holds a frozen copy of a record, or the object itself of a class, as every
  protocol value does. `==` compares records by content and never finds two types equal.

### The types of `std`

A record of `std` has text, `==`, `hash`, and `clone` from its fields, as every record. The
rest is decided here for each exported type:

| Type | Stringable | Equatable | Hashable | Comparable | Cloneable | Default | Other |
|---|---|---|---|---|---|---|---|
| `IoError`, `NetError`, `ProcessError`, `SharedError`, `WorkerError`, `MatrixError`, `RandomError`, `DateError`, `EncodingError`, `RefinementError` | fields | fields | fields | no: errors have no order | yes | no: no error is the natural one | `Error` |
| `fs.FileInfo` | fields | fields | fields | no: by name, size, or time? | yes | no: it describes a file that exists | |
| `date.Date` | ISO 8601 | the moment | the moment | the moment | yes | no: no moment is the natural one | |
| `process.ExitStatus` | fields | fields | fields | no: a code and a signal have no common order | yes | no: one of its fields is always set | |
| `process.ProcessResult` | fields | fields | no: it holds lists | no | yes | no: it describes a process that ended | |
| `io.File` | name | identity | identity | no | no: two objects would close one file | no: no file is the natural one | `Closeable[IoError]` |
| `io.Buffer` | name: its bytes can be invalid UTF-8 | identity: it changes | identity | no | no: write `io.buffer(try b.text())` | an empty one | `Sized` |
| `PersistentVector` | name: a text is that of `to_list()` | elements | elements | no, as for `list` | yes | an empty one | `Sequence` |
| `PersistentMap`, `PersistentSet` | name, as above | elements | elements | no | yes | an empty one | `Sized`, `Iterable`, `Container` |
| `TcpStream`, `Child`, `Pipe`, `SharedBuffer`, `Sender`, `Receiver`, `Worker`, `Task` | no: they are handles, without fields or methods | | | | | | |

`net.close`, `process.close`, and `worker.close` are functions and not methods, because the
handles have none. The first two are also `async`, and the third has no `Result`. So these
types are not `Closeable`, and their functions keep their signatures.

`std` has no enum, and its protocols `Reader` and `Writer` have no types of their own.

### Values that a type creates

These methods are `static`: they are called on the type, not on a value.

| Protocol | Method | Used by |
|---|---|---|
| `Default` | `static fn default() -> Self` | `T.default()` in generic code |
| `Parsable` | `static fn parse(text: string) -> Result[Self, string]` | `T.parse(text)`; reading files and arguments |
| `Bounded` | `static fn lowest() -> Self`, `static fn highest() -> Self` | `T.lowest()`; the start of a search |

```sigil
fn sum[T: Addable & Default](values: list[T]) -> T:
    let total = T.default()
    for value in values:
        total += value
    return total
```

The type that a call gives back is not in its arguments here, so the type argument is
written, `sum[int32]([])`, unless the place of the call already gives it by the rules of
[SEP-021](021-generics.md).

The methods also work on a type that the program names: `int32.default()`,
`list[int32].default()`, `Port.parse(text)`.

**`default`** gives:

| Type | Value |
|---|---|
| numbers, `byte`, `complex` | `0` |
| `bool`, `char`, `string` | `false`, the character U+0000, `''` |
| `list`, `set`, `map`, `Option` | empty, `None` |
| tuples, fixed arrays | the default of each element, when all have one |
| a refinement | the default of its base, when the condition holds for it |
| a record or class with `@derive(Default)` | see [Deriving](#deriving) |
| a class with `static fn default() -> Self` | what the method gives |

A refinement such as `int32 where value > 0` has no default: the compiler knows that `0`
does not meet the condition. A condition that only a run can decide gives none either.
`Result`, enums, unions, `Matrix` (which needs a shape), ranges, functions, iterators, and
handles have none.

**`parse`** accepts exactly what the conversion from a text accepts, such as `int32(text)`,
and gives `Err` where the conversion stops the program, with the same message:
`Err(cannot parse 'x1' as int32)`. There is one difference: `bool.parse` takes only `true`
and `false`. The integers, `byte`, the floats, `bool`, `char`, and `string` have it, and a
refinement of one of these, which also checks its condition: `Err(Port requires value > 0)`.

**`lowest` and `highest`** give the ends of the range of an integer type or a `byte`,
U+0000 and U+10FFFF for `char`, and the two infinities for a float, so that every number
is between them. `string` and `complex` have no ends, and a refinement has none.

A refinement as a type argument satisfies `Default` when it has one. It satisfies neither
`Parsable` nor `Bounded` (E0304): the code of a generic function for `Port` is the code for
`int32`, and would not check the condition. `Port.parse(text)` is written where the type is
known.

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
| `list`, `set` | elements | elements | no | no | yes | yes | yes | elements |
| `array` | elements | elements | elements | no | yes | yes | yes | elements |
| `map` | both | both | no | no | yes | entries | keys | both |
| `Matrix` | elements | elements | no | no | | | | yes |
| tuples | elements | elements | elements | elements | yes | variadic | variadic | elements |
| ranges | no | yes | yes | no | | yes | | yes |
| `Option`, `Result` | contents | contents | contents | no | | | | contents |
| records, enums | fields | fields | fields | with `@derive` | | | | yes |
| classes, by default | name | identity | identity | no | no | no | no | no |

Lists, arrays, and variadic tuples are `Reversible` and `Indexable` too, so they are
a `Sequence`. A set is a `Collection`. Strings and ranges are `Reversible`. A string
gives `char` values and contains strings, and a map gives entries and contains keys,
so neither is a `Collection[T]` of one `T`. Ranges and iterators are `Iterable`.

"Elements", "fields", and so on mean: when every one of them has it. The
equality and hashing of built-in types are those of today.

A type parameter has what its bound requires. With `[T: Stringable]`, `list[T]`,
`Option[T]`, and a record with a field of type `T` are `Stringable` too.

- **Records** print as they are written: `Point { x: 1, y: 2 }`. They are
  immutable, so a clone is the same value.
- **`Option` and `Result`** print as `None`, the value, `Ok(1)`, and `Err(no)`.
- **A variable or a field of type `None`** prints as `None`, and so does a value of a type parameter
  that is `None`. The result of a call that returns nothing has no text: `print(save())` is a mistake (`E0307`).
- **A class prints its name** when it has no `to_string`, for example `Version`.
  Its fields may be private or lead back to itself, so they do not appear.
- **Floats** keep IEEE rules for operators: `nan < 1.0` and `nan == nan` are
  `false`. `compare` and `sort` need a total order, and put NaN last. So do the
  parts of a tuple. `min` and `max` of two floats ignore a NaN, as before.

### Rules for a class

- `equals` without `hash` makes the class unusable as a set element or map key.
  That is an error with this explanation, as in Python. Two equal objects with
  different hashes would be lost in a set.
- `hash` without `equals` is an error at the class. So is a `hash` that a subclass of
  the class with `equals` declares first: it belongs beside `equals` (E0377).
- `x is y` always compares identity. `!=` is always the opposite of `==`.
- Two objects compare with `equals` when both got the method from the same class,
  the one that declares it first. Otherwise they are not equal, so an object with
  `equals` never equals one of a base class without it. Two objects without
  `equals` compare identity.
- `compare` should return zero exactly when `equals` is true. A class that
  declares only `compare` keeps identity for `==`; the linter reports it.
- An object used as a key must not change in a way that changes its hash. The
  compiler does not check this.
- A subclass inherits the methods and can override them. The method of the left
  operand decides. An override of `equals` takes the class that declared it first,
  `other: Money`, because a base-class variable can pass any such object.
- The methods may not perform user effects or block, because the runtime calls
  them in the middle of its own work. `to_string` keeps the exception that
  [SEP-005](005-strings.md) gives to interpolation.
- `equals`, `hash`, `compare`, `contains`, `to_string`, and `clone` cannot have
  `@finishes` ([SEP-025](025-linear-types.md)): an operator or a built-in would end the
  object where the code does not show it (E0411).
- A method with one of these names and another signature stays an ordinary
  method. Using the built-in is then an error that shows the expected
  signature.

### Order

- `<`, `<=`, `>`, `>=`, `min`, `max`, and `sort` compare the result of
  `a.compare(b)` with zero. The operands have one type, as for `==`.
- Two tuples compare part by part. The first parts that differ decide, then the
  length of two variadic tuples.
- `min` and `max` give the first value when the two have the same place.
- `a.compare(b)` works on every type of the `Comparable` column above.
- Two values of a protocol have no order, because each can have another type, and
  a type parameter does not accept them for the same reason. `a.compare(b)`
  compiles for them and traps when the types differ, as every `Self` argument does.
- An `Option` has no order: nothing says where `None` belongs.

### Iteration

- An operation on an object is the call of its method. `for x in shelf`,
  `iter(shelf)`, `shelf |> take(2)`, and `[...shelf]` read `shelf.iter()`, and
  `reversed(shelf)` is `shelf.reversed()`. Effects, `async`, contracts, purity, and
  the end of a `linear` object follow the call as if the program had written it.
- A loop over an object is a loop over an iterator
  ([SEP-028](028-iterator-values-and-consumption.md#for-consumption)). It can fail,
  so the function returns `Result[..., PipelineError]` or `Result[..., Error]`, and the loop cannot be in a
  `finally`. A loop that ends early releases the iterator, and a generator then runs
  its `finally` blocks.
- A direct loop over a list, set, array, range, string, or tuple does not change. It
  does not use an iterator and cannot fail, and neither does one over a map
  ([SEP-006](006-control-flow.md#for)). As `T: Iterable[Entry[K, V]]` a map gives entries.
- A loop over an object whose `iter` gives `Iterator[Entry[K, V]]` gives the key with one
  name, and the key and the value with two, as a loop over a map does. This is also the rule
  for a value of `Iterable[Entry[K, V]]`, where a `MultiMap` gives a key once for each value,
  because only `iter` is known. `for entry in value.iter()` gives the entries.
- An iterator is `Iterable`, and its `iter()` is the same cursor, not a new one.
- When a collection changes while an iterator reads it, the next step gives
  `source_mutated`. This also holds for `reversed`.
- `x in shelf` is `shelf.contains(x)`, after both operands were evaluated, from left
  to right. A class with `iter` and no `contains` has no `in`: the error shows the
  method to declare. `contains` cannot perform an effect or end the object. Inside a
  list, set, array, or tuple, `in` compares with `equals`, as before.
- `[...x]` takes every `Iterable` and iterator. For a built-in collection it is a copy
  of the elements. For an object, a value of a type parameter, or an iterator, it is
  `[...try to_list(x)]`, so the function returns a `Result`. A map is spread as
  `[...iter(m)]`.
- `Indexable` is the method `get`. There is no index syntax for a list or an object.
- A `Matrix` has none of these protocols ([SEP-059](059-numeric-matrices.md)). The
  error names `to_flat_list()` and `to_rows()`.
- A bound gives the types that it names. `fn first[E, T: Iterable[E]](values: T) -> E`
  is called as `first(shelf)`, without the type `E`
  ([SEP-021](021-generics.md)).

### Which rule an operator follows

One function of the analyzer decides it, `_binary_result` in
`src/analyzer/expressions/core.py`. It takes the first of these that applies:

1. A junction applies the operator to each of its values, and each result follows
   this list again.
2. A literal takes the type of the other operand.
3. `and` and `or` take `bool`. `==`, `!=`, `in`, `not in`, `is`, and `is not` follow
   the rules of equality and identity above. A matrix has these too.
4. With a matrix on either side, the operator is the elementwise one of
   [SEP-059](059-numeric-matrices.md), or an error. A matrix never gets an operator
   from a protocol, so `m < n` cannot start to mean one `bool` for two whole
   matrices.
5. `<`, `<=`, `>`, and `>=` follow the order above.
6. `+`, `-`, `*`, and `/` call the method of the [arithmetic](#arithmetic) protocol when
   the left operand is an object, a type parameter with that bound, or a record that
   derives it.
7. The other operators need numbers.

A matrix or a number is never an object, so 4 and 6 do not overlap. A bound
`[T: Addable]` with a matrix as `T` is the one place where both meet: the specialized
body has a matrix, and rule 4 applies to it.

An operator that calls a method calls it through the vtable, so a contract of the
method ([SEP-047](047-design-by-contract.md)) is checked, and a `pure` function that
uses the operator needs a method without side effects.

### Deriving

Most classes want the obvious version. `@derive` writes the methods from the
fields:

```sigil
@derive(Stringable, Equatable, Hashable, Comparable, Cloneable)
class Version:
    pub major: int32
    pub minor: int32

    fn new(major: int32, minor: int32):
        self.major = major
        self.minor = minor
```

`@derive` is an attribute of the compiler, like `@repr(C)`
([SEP-038](038-ffi.md)), and nothing runs for it: it is no decorator of
[SEP-014](014-decorators.md). It goes before a class, record, or enum of a module,
once, and can stand with the decorators of a class. A class accepts the five names
above, and `Addable`, `Subtractable`, `Negatable`, and `Default`.

**The methods.** Each is an ordinary `pub` method of the class, written as source, so
it runs, is overridden, and conforms like one that the author wrote:

| Protocol | Methods | What they do |
|---|---|---|
| `Stringable` | `to_string` | `Version { major: 1, minor: 2 }`, with every field |
| `Equatable` | `equals` | `equals` of each field, until one differs |
| `Hashable` | `equals`, `hash` | the hash of all the hashes |
| `Comparable` | `compare` | `compare` of each field; the first that differs decides |
| `Cloneable` | `clone` | a new object with the clone of each field |
| `Addable`, `Subtractable` | `add`, `subtract` | a new object with the sum or difference of each field |
| `Negatable` | `negate` | a new object with the negation of each field |
| `Default` | `static default` | a new object with the default of each field |

A method that the class declares wins over a derived one. With one exception: a class
with its own `equals` cannot derive `hash`, because the two must read the same fields.

**The fields.** All of them count, also the private ones, and also those that a base
class keeps private: the author of the class asked for the methods. Static fields do
not count. The fields of the bases come first, in the order of the bases, and then those
of the class, in the order of the declaration.

Each field needs the protocol. Otherwise the error is at the field and names the
protocol (E0410).

**Subclasses.** `to_string` and `clone` can be derived again in a subclass, which then
has its own fields in them. `equals`, `hash`, and `compare` cannot: one class decides
for all the objects that compare with each other, so a subclass that inherits one of
them gets an error for deriving it. A derived `equals` of a base class compares the
fields of the base class only.

**Names.** One `@derive` names every protocol of a type, each of them one time (E0410).

**Generic classes.** A derived method exists for the type arguments whose fields have
the protocol. `Box[int32]` can be ordered and `Box[list[int32]]` cannot; the error is
where the program orders it, and names the field. `to_string` is stricter, as every
generic body is: a type argument without a text is an error where the object is made.

**Arithmetic.** `Multipliable` and `Divisible` cannot be derived: the product of two
vectors is no vector of products by nature, so the author says what it is. An abstract
class cannot derive the others, because they make an object, and neither can a subclass of
a class that has them: an override keeps the signature, which gives the base class. A derived
operation does not run `new`, and checks what a new value must hold: the condition of
each refined field, and the invariants of a record. A result that breaks one traps.

**Default.** The derived `static fn default() -> Self` gives each field the default that
its declaration has, and otherwise the default of its type. A field whose type has none is
an error at the field. It does not call `new`, whose parameters need not be the fields. The
rules for abstract classes and subclasses are those of arithmetic, and the invariants of a
record are checked in the same way. A class whose fields without a declared default lead
back to the class has no end, and is an error.

**Records and enums** have everything except an order, arithmetic, and a default. Both
accept `Comparable`, and a record also `Addable`, `Subtractable`, `Negatable`, and
`Default`. An enum has no variant that is the natural default, so it cannot derive
`Default`. A record
compares its fields in order. An enum compares the variants in the order of their
declaration, and then the fields of the variant.

### Cloning

`clone(x)` gives a value that shares nothing that can change, and `x.clone()` is the
same. It is the only copy of an object: lists, sets, maps, and arrays hold the object
itself ([SEP-009](009-collections.md)), and `[...items]` makes a new list with the same
elements.

| Value | Its clone |
|---|---|
| numbers, `bool`, `char`, `string`, ranges, `None` | the same value |
| tuples, records, enums | the same value: they hold frozen copies already |
| `list`, `set`, `map`, `array` | a new collection with a clone of each element, key, and value |
| `Matrix` | a new matrix |
| `Option`, `Result`, unions | the clone of what it holds |
| persistent collections | the same object, or a new one when an element can change |
| an object | what its method `clone` returns |
| a protocol value | what the method `clone` of its object returns, when the protocol requires it |
| functions, iterators, tasks, junctions, files, and other handles | an error (E0305) |

- The clone of a frozen list or object, such as one inside a record, can change.
- A class needs a method `clone(self) -> Self`, written or derived. There is no default,
  because a copy of an object that stands for something, such as a window, is wrong.
- A derived `clone` does not run `new`. It fills the fields from the clones of the
  fields of the source, which has valid ones, so refinements stay true.
- A clone returns the class of its object. So `clone` is the one method whose override
  returns its own class and not that of the base, and a concrete subclass of a class with
  `clone` must have its own, written or derived (E0377). Otherwise a clone made through
  a variable of the base class would lose the fields of the subclass.
- **A cycle has no end.** An object that leads back to itself makes a derived `clone`
  recurse until the stack is full, as `==`, `hash`, and the text of such an object do.
  Its class writes a `clone` that knows which link to leave out.
- An object that two fields share becomes two objects in the clone.
- A `linear` or `affine` variable ([SEP-025](025-linear-types.md)) cannot be cloned
  (E0395): a second owner is what the word excludes.

### Generic code

Inside a function with a bound, the operators and built-ins of that protocol
work on `T`: `<` with `Comparable`, `==` with `Equatable`, `len(x)` with `Sized`,
`for` with `Iterable`. Each specialization uses the operation of its type, so
`largest[int32]` compares two integers directly and calls nothing.

As the type of a value (`let item: Stringable = ...`), a core protocol accepts
classes, as today, and records for the protocols that they have. Numbers and
collections as protocol values need boxing, and come later. The protocols of arithmetic
accept a record only as a bound.

## Changes to protocols

[SEP-017](017-protocols.md) has no way to combine protocols today. Three
additions make the core protocols possible, and every program can use them:

1. **A protocol can extend others.** `protocol Hashable(Equatable):` requires
   the members of both. A value that conforms to `Hashable` is accepted where
   `Equatable` is expected. A cycle is an error, and so are two parents that
   require the same name with different signatures.
2. **A type parameter can have several bounds**: `T: Comparable & Stringable`.
   The `&` is the one that combines effects.
3. **A protocol can require a `static` method.** It is called through the type
   parameter, `T.default()`. A protocol with a static member is only a bound: as
   the type of a value it is an error, because a value carries no type to call it
   on.

A protocol still has no method bodies. A default body would need a class to say
that it wants the protocol, and conformance is by structure. A function with a
bound does the same work, as `sum` above.

## What is not included

- **Mixed arithmetic** (`vector * 2.0`), `%`, `**`, `//`, and bit operators on classes.
- **Truth values.** A condition is a `bool`; `if items:` stays an error.
- **Closing automatically** (`with` in Python, try-with-resources in Java, `Drop`
  in Rust). `Closeable` is the protocol that such a statement needs; the
  statement needs its own SEP, with [SEP-024](024-regions.md).
- **Index syntax.** Sigil reads with `get`.
- **Objects called as functions** (`__call__`, `invoke`). A closure does this.
- **Number conversion** (`int32(x)` of a class).
- **Format options** (`{x:.2}`). Interpolation has no such syntax yet; a
  `Formattable` protocol comes with it.
- **JSON and other encodings** (`Codable` in Swift, `serde` in Rust). They come
  with the JSON module and reuse `@derive`.
- **Ranges of user types** (`Strideable` in Swift), such as a range of dates.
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

- A class with a method `add`, `subtract`, `multiply`, `divide`, or `negate` of
  the core signature gains the operator. It was an error before.
- `print` of a record, class, `Option`, or `Result` compiles. It was an error.
- A class that already has a method `equals`, `hash`, `compare`, `contains`,
  `iter`, or `clone` with exactly the core signature changes: `==` calls
  `equals`, and so on. This is what its author most likely meant.
- `list.contains`, `in`, sets, and map keys follow the new `==` of a class.
- A subclass of a class with a core `clone` needs its own, and a core method cannot have
  `@finishes`. Both compiled before.
- `Default`, `Parsable`, `Bounded`, and `MapPart` are names of every module, which a declaration hides.
- `clone` is a built-in name. A function or an import of a program with that name hides it.

## Current state

All phases are implemented. [SEP-017](017-protocols.md#protocols-that-extend-others)
and [SEP-021](021-generics.md#bounds) have the rules of phase 1. Of phase 2:

- `Stringable` and `Sized` are in `src/std/language/core.sl`. Only the module that names
  `Sized` declares it.
- Each type has one function that writes its text (`src/codegen/expressions/text.py`).
  They write to a sink (`src/runtime/text.c`): standard output for `print` of a
  collection, one string for the rest. The parts of a value allocate nothing.
- The report of a failed `assert` shows every value that has a text.

Of phase 3:

- `Equatable` and `Hashable` are in `src/std/language/core.sl` too.
- A class with `equals` gets its own entries for equality and hash in the table of
  operations of its type (`src/codegen/typeops/methods.py`). They call the method
  through the vtable. A class without it keeps the shared entries, which compare
  identity, so its code does not change.
- The runtime holds a collection while it compares or hashes its elements.
- [`std.data.collections`](053-persistent-collections.md) has `==` and `hash(x)` through
  its methods `equals` and `hash`. Its collections never change, so they are keys
  when their elements are. The compiler has no other rule for their equality.
  `hash(v)` is the public form: the method `hash` of these classes is private.

Of phase 4:

- `Comparable` is in `src/std/language/core.sl`.
- Each type with an order that is not one instruction has one function that compares
  two of its values (`src/codegen/typeops/ordering.py`). Operators, `min`, `max`,
  `compare`, and `sort` call it. The table of operations of a type did not grow.
- `sort` of numbers, characters, and strings uses the same functions of the runtime
  as before. It was stable already.
- `sort` holds its list, and `<`, `min`, and `max` hold their operands, while a method
  runs.

Of phase 5:

- The six protocols are in `src/std/language/core.sl`.
- The analyzer writes the call (`src/analyzer/expressions/iteration.py`): the source of
  the loop, of the stage, or of the spread becomes the node of `source.iter()`. Later
  passes and code generation have no rule for objects.
- The built-in types have the methods `iter()` and `reversed()`, so that a specialized
  body has them. `reversed` is one flag of the iterator of `src/runtime/iterator.c`,
  which reads from the end and copies nothing.
- `x in shelf` keeps its node, with the call of `contains` on two names for the
  operands.
- `PersistentVector` is a `Sequence`, `PersistentSet` a `Collection`, and
  `PersistentMap` an `Iterable` of entries and a `Container` of keys
  ([SEP-053](053-persistent-collections.md)).

Of phase 6:

- `Cloneable` is in `src/std/language/core.sl`. Each type that can change has one function that
  copies a value (`src/codegen/typeops/cloning.py`). The table of operations did not grow.
- `@derive` adds the methods after the classes are known, before any body is analyzed
  (`src/analyzer/classes/derive.py`). Their nodes have the position of the name in the
  attribute, where an error about the method points. `--verbose` shows them in the class.
- The order of records and enums is one function for each type, as for tuples.

Of phase 7, the arithmetic:

- The five protocols are in `src/std/language/core.sl`.
- The analyzer writes the call of an operator on an object, a record, or a type parameter
  (`src/analyzer/expressions/arithmetic.py`), and `a += b` as `a := a + b`. A target such as
  `list.get(0).total` reads the object that holds the field once.
- A call on a built-in type or a record is code at the place of the call
  (`src/codegen/typeops/arithmetic.py`). For a number it is the operator, and then the
  checked conversion to the type of the operands.

Of phase 7, the values that a type creates:

- The three protocols are in `src/std/language/core.sl`.
- A type of the language can stand before a member in an expression: `int32.default()`,
  `list[int32].default()`. The node has the type in its metadata, as `T.default()` has.
- One table says which types have each method (`src/analyzer/static_values.py`), and
  `src/analyzer/expressions/static_values.py` gives the reason when one has none.
- A default is emitted as the literal of the type (`src/codegen/typeops/static_values.py`),
  so ownership and declared defaults have no second rule. `sigil_try_parse` in
  `src/runtime/cast.c` shares the readers of the conversions.
- Purity follows the defaults of the parts, and the declared defaults of the fields.

Of phase 8:

- `Closeable` and `Error` are in `src/std/language/core.sl`.
- A type test on a protocol value (`src/analyzer/unions/protocol_tests.py`) uses the
  narrowing and the patterns of unions. For a record it compares the tag of the witness, and
  for a class the vtable of the object (`src/codegen/union_patterns/members.py`), so it finds
  the real class of an object that was converted as its base class.
- `try` converts the error as `return Err(...)` does, also inside `try:` with a `catch`.
- A module has the witness of a record that it converts and does not name, such as the
  error of a function of `std`. Before, code generation failed.
- `Self.make()` is a call of a static method of the class around it
  ([SEP-012](012-classes.md)).

Implemented before them: content equality and hashing of records, iterators as
the value of `iter`.

## Known limits

- An `Error` has no type test for a type parameter: `x is NotFound` needs a value of type
  `Error`, not of a type `E: Error`. Give the value to a parameter of type `Error` first.
- Two records in the arms of one ternary do not join to a protocol:
  `return late ? A { ... } : B { ... }` is an error for a result of type `Error`. Write two
  `return` statements. `late ? Err(A { ... }) : Ok(1)` works.
- An `Option[Error]` has the members `None` and `Error`. Test for `Error` first, or use a
  `match`, and then for the type.
- A record has no field of type `Error`, by the rule for every protocol value
  ([SEP-016](016-records.md)). An error that keeps its cause is a class.
- `--verify` does not follow a function with a value of a protocol, and says so.
- An `Error` cannot go to another worker, because it can hold an object. Send the record. An
  entry can return a `Result[T, Error]`: its message crosses
  ([SEP-045](045-workers-and-isolates.md#errors-that-cross)).
- `Closeable` has no use in the language itself until there is a statement that closes
  ([SEP-024](024-regions.md)), and the handles of `std` do not conform.

## Dependencies

- [SEP-017](017-protocols.md): protocols, bounds, and structural conformance.
- [SEP-021](021-generics.md): specialization of bounded code.
- [SEP-028](028-iterator-values-and-consumption.md): `Iterator[T]`.

Optional: [SEP-049](049-sum-types.md) for enums. It helps
[SEP-053](053-persistent-collections.md), whose collections become usable with
`==` and as keys, and [SEP-047](047-design-by-contract.md), whose contracts
compare values.

## Phasing

1. Protocols that extend others, several bounds, and static requirements.
   **Implemented.**
2. `Stringable` and `Sized` everywhere: `print`, `string`, records, `Option`,
   `Result`, and the built-in types as bounds. **Implemented.**
3. `Equatable` and `Hashable`, with `hash(x)`. **Implemented.**
4. `Comparable`: operators, `min`, `max`, and a stable `sort`. **Implemented.**
5. `Iterable`, `Reversible`, `Container`, `Indexable`, and the two combined ones.
   **Implemented.**
6. `Cloneable`, `clone(x)`, and `@derive`. **Implemented.**
7. Arithmetic, then `Default`, `Parsable`, and `Bounded`. **Implemented.**
8. `Closeable`, `Error`, the types of `std`, and enums. **Implemented.**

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

## Decisions

- **`Closeable.close` allows `Blocking`.** Without it `File` could not conform, because its
  `close` writes what is left. Two protocols, one of them blocking, were the alternative.
- **A handle is not `Closeable`.** `net.close(stream)` is `async`: a method that waits inside
  an `async` program would stop the other tasks. Proposed for the time when handles have
  methods ([SEP-024](024-regions.md)): a protocol of its own, `async fn close(self)`. Making
  classes of the handles now would change `std.network.net` and `std.system.process` for no use yet.
- **An enum is no `Error`.** "Every variant has a `message`" was the alternative. It would
  give an enum a field that only generic code can read, and a new variant without it would
  break callers far away. A record with the enum in a field needs no rule, and keeps the
  exhaustive `match` on the reason.
- **A type test on a protocol value is allowed, and is needed for `Error`.** Without it a
  function that returns `Result[T, Error]` hides the reason forever. A `Union` of the errors
  stays the choice when the callers have to handle each one: its `match` is exhaustive.
- **An object also has the type of its base classes in a test**, so `e is Base` is true for
  an object of a subclass. The order of the arms decides, as everywhere in `match`.
- **`main` accepts `Result[None, Error]`, and not each record that conforms.** One rule is
  enough, because every error converts to it. The line on stderr has no code, because the
  protocol has none.
- **A class without `to_string` prints its name.** `print` never fails to compile
  for a value, which helps most while debugging.
- **`Container` is a protocol of its own**, so that generic code can ask for it.
- **`compare` returns an `int32`.** An `Ordering` enum can be added later beside it.
- **`sort` with a function (`items.sort(by=...)`) is a separate change** to
  [SEP-009](009-collections.md). It does not depend on a protocol.
- **Arithmetic is included**, with operands of one type and never for text.
- **A child protocol can repeat a requirement of its parent**, with the same
  signature, so that a protocol can be read alone.
- **`pass` is the body of a protocol that only joins its parents**, as in a
  function without statements.
- **Bounds of a type parameter are compared by name.** `T: A & B` does not
  satisfy a bound `Both`, even when `Both` only joins `A` and `B`: a requirement
  added to `Both` later would break the caller.
- **A static requirement cannot perform user effects**, like the other methods of
  the core protocols.
- **A built-in type satisfies by the shape of the protocol, not by its name.** A
  protocol of the program that requires only `to_string` or `len` accepts the
  same built-in types as a bound, as it accepts classes.
- **A built-in value is not a protocol value.** `let x: Stringable = 1` is an
  error: a protocol value points to an object or a boxed record. `[T: Stringable]`
  takes the number without a box. A record can be a `Stringable` value.
- **The text is that of the object, not of the type it is seen through.** An
  object of class `Dog` held as its base class `Animal`, or as a protocol value,
  shows the `to_string` of `Dog`, or `Dog` when it has none. A record held as a
  protocol value shows its fields.
- **Through a base class or another protocol, only a `Stringable` method runs.**
  When the `to_string` of a subclass performs an effect, blocks, or has another
  signature, an object seen as its base shows the name of its own class. The code
  that prints cannot know of the effect, and an error there would make a new
  subclass break programs that print the base.
- **A protocol value satisfies the bounds of its own protocol and of its
  parents**, so `[T: Named]` takes a value of type `Named`. The exception is a
  protocol where a method takes another `Self`, because two such values can have
  different types. A protocol with associated types is also excluded.
- **The name of a class satisfies only `Stringable`.** Another protocol that
  requires `to_string` asks for a method that the author wrote.
- **A `to_string` that performs an effect or blocks works on a variable or a
  field**: `print(x)`, `string(x)`, `` `{x}` ``. Inside a list or another value the
  runtime calls it, where no handler can run, so that is an error. So is an
  unnamed value such as `print(make())`.
- **What `to_string` itself prints goes to standard output**, before the text
  that it is part of.
- **A collection cannot change while a method of its elements runs.** The runtime
  calls `to_string` in the middle of its own work, so a `to_string` that appends
  to the list that `print` is showing traps: `cannot change a list while a method
  of its elements runs`. It can replace the variable that holds the list, because
  the operation keeps the value alive until it ends.
- **The same rule holds for `equals` and `hash`.** They run inside `contains`, `in`,
  `==`, `add`, `get`, and the rest, and a change to a collection that the operation
  reads traps with the same message. A tuple holds a frozen copy of a set, and the
  copy hashes its elements again, so `(keys, 1)` follows the rule too.
- **Equality is decided by the class that declares `equals` first.** Letting the
  left operand decide alone would make `a == b` and `b == a` differ for a base
  class without `equals` and its subclass with it. An override can still break
  the symmetry; the compiler does not check that.
- **A key type can be a base class without `equals`.** Its objects may belong to a
  subclass that has `equals` and no `hash`. Such objects all have one hash there: the
  set is correct and slower. The subclass itself as the key type is an error.
- **`hash` is declared beside `equals`.** If a subclass could add it, an object would
  have that hash as a value of the subclass and the shared one as a value of the
  class that declares `equals`. Letting a variable of the base class find the new
  method was the alternative; it makes the base class a key only for some objects.
- **The hash of a key is not checked again.** A key whose hash changes after it was
  added is not found, as in Python and Java. The program stays safe.
- **A class without `equals` satisfies `Equatable` and `Hashable` only as a bound**,
  with identity. As the type of a value, `let x: Equatable = ...`, it needs the
  methods.
- **Records can be `Equatable` and `Hashable` values.** Then `a.equals(b)` traps when
  the two hold different types, as every `Self` argument does
  ([SEP-017](017-protocols.md)), and `a == b` is `false`.
- **`x.equals(y)` and `x.hash()` work on every type that has the operation**, as
  `x.to_string()` does, so generic code can use either form.
- **Functions, iterators, tasks, and junctions are not `Equatable`.**
- **A range compares by content**: the start, the stop, the step, and whether the stop is
  included. It compared by identity before, so `(0..3) == (0..3)` was `false` for a value
  that cannot change. Comparing the elements, as Python does, was the alternative: `0..3`
  would equal `0..=2`, and all empty ranges would be equal.
- **`hash(x)` gives no promise between runs or versions.** It is only equal for
  equal values in one run. Today it is the same in every run, and so anybody can compute
  it. Sets and maps therefore use a hash with a secret, which each process draws at its
  start ([SEP-009](009-collections.md#hash-index)).
- **Tuples use the total order of `compare` for `<` too.** Comparing the float
  parts with the IEEE `<` was the alternative. Then `(nan, 1)` and `(nan, 2)` would
  have no order, and `<` and `sort` would disagree on the same two tuples.
- **Two protocol values have no order**, an error when the program is compiled.
  Letting `<` trap when the types differ was the alternative, as `a.compare(b)` does.
  An operator does not look like a call that can fail, and a bound finds the problem
  earlier.
- **A bound gives `<` by the shape of its method.** `[T: Ranked]` has it when `Ranked`
  requires `compare(self, other: Self) -> int32`, also without `Comparable` as its
  parent. Conformance is by structure everywhere else.
- **A list cannot change while it is sorted.** The rule for `equals` holds for
  `compare`: a change traps, and replacing the variable is allowed.
- **A loop over an object can fail, as a loop over an iterator does.** Letting a loop
  stop the program when its iterator fails was the alternative, so that a `main`
  without a `Result` could use it. [SEP-028](028-iterator-values-and-consumption.md)
  rejects that, and one rule for all iterators is easier to know.
- **`in` never reads an iterator.** Python tries `__iter__` when a class has no
  `__contains__`. Here it would hide a loop that can fail behind an operator that gives
  a `bool`. `to_list` or a loop says it.
- **`contains` performs no effects through `in`**, as `equals` and `compare` do not
  through their operators. `shelf.contains(x)` can perform them.
- **A spread of an object, and of an iterator, returns its error to the caller.** An
  explicit `...try to_list(x)` was the alternative, and it still works. The literal has
  the same rule as the loop.
- **A string and a map are not a `Collection`.** Their `in` takes another type than the
  one that they give. A `Collection[char]` for strings would make `'ab' in text` and
  `text.contains` disagree inside generic code.
- **A set and a map are not `Reversible`.** They keep the order of insertion, but
  removing an element compacts them, and no other use needs the reverse.
- **`reversed` is a name that a program can use again**, as every built-in function.
- **A pure function cannot loop over a value of a type parameter.** Its `iter` can give
  an iterator that already exists, and reading one changes it. A pure function takes the
  list.
- **`clone` is deep.** A shallow one exists: `[...items]`. Rust and Swift copy in depth;
  Java and Python have both under similar names, and the wrong one is a common mistake.
- **A record or a tuple is its own clone.** What it holds is frozen, so nobody can tell.
  A copy that can change was the alternative, and no code could change it.
- **No default `clone` for a class.** Its error shows both ways to declare one.
- **A derived `clone` does not call `new`**, whose parameters need not be the fields.
- **A cycle in a clone is not found.** A table of the objects that were copied would find
  it, and cost every clone a lookup for each object.
- **A subclass must have its own `clone`.** The alternatives were a silent copy that loses
  fields, and a copy by the compiler that ignores what the base class wrote.
- **`equals`, `hash`, and `compare` are derived once in a hierarchy.** A subclass whose
  `equals` reads more fields than that of its base makes `a == b` and `b == a` differ.
- **Private fields count in a derived method**, and so in a derived text. A class with a
  secret writes its own `to_string`.
- **A protocol that a record or an enum has already is an error in its `@derive`**, not a
  no-op, so that the list says what the line adds.
- **The derived methods of a generic class depend on its arguments**, without a bound on
  the class. A bound would forbid `Box[list[int32]]` because it has no order.
- **`@finishes` is rejected at the declaration of a core method.** An error at each `==`
  was the alternative; the method could never be used by what its name promises.
- **No protocol for `%`, `**`, `//`, and the bit operators.** They are operations on
  numbers, and a class that wants one gives it a name. A protocol for each operator, as
  in Rust and Python, was the alternative.
- **`a += b` makes a new object.** A method that changes the object in place, as
  `__iadd__` in Python and `AddAssign` in Rust, was the alternative: every other variable
  that holds the object would change with it.
- **Integers are not `Divisible`.** A `divide` that rounds was the alternative. It would
  give another result than `/` gives for the same two values.
- **The protocol gives `Self` for narrow types too.** Returning the wider type of
  `byte + byte` was the alternative, and then `total += value` would not compile inside
  generic code. Changing `+` of two `byte` values everywhere would break programs.
- **Numbers have `x.add(y)` and the others as methods**, as they have `compare`, so
  generic code can use either form.
- **A matrix has the bounds of its own operators.** Leaving it out was the alternative:
  a `sum` for numbers and vectors is a main use of `Addable`. The prefix `-` does not
  take a matrix ([SEP-059](059-numeric-matrices.md)), so it is not `Negatable`.
- **`complex` has all five.** It has no order, so it has no bounds.
- **No rule for a subclass that inherits an operator.** Requiring an override, as `clone`
  does, was the alternative. A sum loses no object, and the signature says its type.
- **Operators may perform effects.** `equals` and `compare` cannot, because the runtime
  calls them. No runtime code calls `add`, so the ordinary rule for a call holds.
- **`Multipliable` and `Divisible` are not derived**, and an enum derives no arithmetic
  (E0410): two values can hold different variants.
- **A derived operation checks refinements and invariants.** `clone` does not, because it
  copies valid values. Here every field is new.
- **A refinement does not conform.** Checking its condition after each operation was the
  alternative, and generic code would then trap in the middle of a sum. Taking the base
  type without a word, for the elements of a `list[Percent]`, was another: a `list[Percent]`
  is no `list[int32]`.
- **A record is no value of an arithmetic protocol.** Making the tables that a protocol
  value needs was the alternative. Two such values have no operator, so nothing uses them.
- **Neither an abstract class nor a subclass of a class with the method derives it.** The
  first makes no object. For the second, an object of the subclass from `add` needs another
  signature, or a covariant result, which overrides do not have.
- **`a += b` on an `Option` of an object is an error**, as `a + b` is. Adding to the value
  when there is one was the alternative, and it hides the missing case.
- **A derived `default` uses the declared default of a field first.** The default of the type
  for every field, as in Rust, was the alternative: `A()` and `A.default()` would then
  differ for the fields that the author gave a value.
- **It does not call `new`.** Calling it for a class whose parameters all have defaults
  was the alternative. A `new` can perform effects, and then the derived method could too.
- **A refinement has a default only when the condition is known to hold.** Taking the
  value nearest to zero was the alternative, and `1` as the default of `value > 0` is a
  guess. A check in the run was another: `default` would stop the program.
- **`Result` and enums have no default.** The first variant, as in C, was the alternative.
  The author can write a function, and a class can hold the enum with a declared default.
- **`Matrix` has no default.** One of 0 rows was the alternative, and it adds to nothing.
- **`parse` gives `Result[Self, string]`.** An `Option`, as `Int("1")` in Swift, loses the
  message. An own error type would be one more name for a text.
- **`parse` shares the code of the conversion.** A stricter grammar was the alternative, and
  a text that `int32(text)` accepts would then be an error in `int32.parse(text)`.
- **`bool.parse` takes only `true` and `false`.** `bool(text)` also takes `1`, `0`, an empty
  text, and capital letters. A reader of files wants to know that a word is no `bool`.
- **`complex` has no `parse`**, because it has no conversion from a text.
- **Floats have infinity as bounds.** The largest finite number, as in Rust and Java, was
  the alternative: the search for a minimum that starts with it is wrong for infinity.
- **A `string` has no bounds.** The empty text is the lowest, and there is no highest.
- **The methods work on every type that a program can name**, and not only on a type
  parameter. `int32.lowest()` replaces the constants of other languages.
- **A refinement conforms to `Default`, but not to `Parsable` and `Bounded`.** Making other
  code for `Port` than for `int32` was the alternative, and it would double every generic
  function that a refinement uses. The default is the same value for both.
- **A subclass of a class with `default` neither derives nor declares it again**, by the rule
  for every static method: an override keeps the signature, which gives the base class.
- **A core name can be declared or imported again.** The new one hides the core
  protocol in that module, so that later phases do not break programs.
- **`std.language.core` cannot be imported**, because every module has its protocols.

> **Accepted change, not implemented:** [SEP-095](095-complex-numbers-as-elements.md) adds
> `complex.parse`, and `complex` stops being `Hashable`: `hash(z)` becomes an error. The tables and
> rules here are what the compiler does today.

## Status

Implemented. See [Current state](#current-state).

## See also

- [Protocols](017-protocols.md)
- [Built-in functions](008-builtins.md)
- [Classes](012-classes.md)
- [Records](016-records.md)
- [Collections](009-collections.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Recorded protocols and generics as the foundations for the core protocol catalog.

### Update — 2026-12-30

- Linked the accepted parsing and hashing changes of SEP-095.

### Update — 2027-01-01

- [SEP-122](122-unified-test-api.md) replaced `assert_eq` and `assert_matches`
  with forms of `assert`. A value without text now shows as its type.
