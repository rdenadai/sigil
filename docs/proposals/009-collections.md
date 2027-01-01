---
sep: 009
status: implemented
proposed: 2026-09-11
approved: 2026-09-11
implemented: 2026-09-22
superseded-by:
categories: [collections, fundamentals]
depends-on: [003]
related: [028, 053, 080]
---
# Collections and Generic Types

> **Status:** implemented. Arrays use reference-backed handles with shared
> mutation versions, fixed tuples snapshot class elements deeply, and
> `tuple[T, ...]` values use immutable runtime handles. Lists, sets, maps, and
> arrays hold objects and nested collections themselves, not copies. `print` accepts
> collections of primitive values, nested to any depth. Tuples print in
> parentheses, as `(1, 2)`, `(1,)` and `()`.

**Guide:** [Collections](../lang/02-intermediate/01-collections.md). **Example:** [`08-collections.sl`](../examples/02-intermediate/08-collections.sl), [`08a-collection-operations.sl`](../examples/02-intermediate/08a-collection-operations.sl).

## Overview

Sigil has five collection forms: arrays, lists, tuples, sets, and maps. The
collection type is written with brackets after its name, while the literal
shape identifies the value at expression level.

| Type | Annotation | Literal | Example |
|---|---|---|---|
| Array | `array[T, N]` | `![...]` | `![1, 2, 3]` |
| List | `list[T]` | `[...]` | `[1, 2, 3]` |
| Tuple, variable length | `tuple[T, ...]` | `(...)` | `(1, 2, 3)` |
| Tuple, fixed shape | `tuple[T, U]` | `(...)` | `(1, 'ok')` |
| Set | `set[T]` | `{...}` | `{1, 2, 3}` |
| Map | `map[K, V]` | `{K: V}` | `{1: 'one'}` |

The parser builds collection-specific AST nodes. Element homogeneity, length,
key uniqueness, mutation, and runtime behavior belong to later compiler stages.

An element can have the type `None`, also when it comes from a call that returns nothing. The call is
made, and the collection holds that `None`: `[print('a'), print('b')]` is a `list[None]` of two.
A field of a record, a class, an enum variant, or a protocol has the same rule, and so does a parameter:
`note: None` is a type like the others, and `Reply { note: print('a') }` prints `a` and holds the `None`.

Tuples are the exception to collection mutability: their immutability is a
language rule, not an optimization detail.

Homogeneous variadic tuples accept any non-empty number of values assignable to
`T` and are valid sources for `for` and `iter(tuple_value)`. Fixed tuples, also
those whose elements share one type, remain positional values and are neither.

SEP 028 defines the lazy iterator view of these sources. It covers `list`, `set`, `array`, `map`, integer ranges, strings, and homogeneous tuples.
An iterator is single-pass and returns owned element values. It is not a second
collection representation. Mutable collection handles invalidate active
iterators after observable mutations.

## Arrays

Arrays use the `![...]` literal form and a compile-time length:

```sigil
let fixed: array[int32, 3] = ![1, 2, 3]
let bytes: array[byte, 3] = ![b'a', b'b', b'c']
```

The `!` distinguishes an array literal from a list literal. An empty array
needs an annotation so the element type is known:

```sigil
let empty: array[int32, 0] = ![]
```

`N` is part of the array type and must be known at compile time. Integer
literals, bindings with a currently known integer value, and supported integer
expressions are allowed. The analyzer resolves the value when it reads the
annotation; later rebinding does not change the resolved type:

```sigil
let a: int8 = 8
let N = a
let values: array[int8, N] = ![0, 1, 2, 3, 4, 5, 6, 7]
a := 16
```

A function signature reads module bindings at its position in the file. A binding
has no known value there if an earlier module statement writes to it, even in a
branch that does not run, or calls something while a function of the module
writes to it. Use a `const` or a binding that is not reassigned.

Parameters, input, function calls, and other runtime values cannot be used for
`N`. Arrays with different lengths are different types. There is no conversion
from an iterable, such as `range(N)`, to an array. The only values that become an
array while the program runs are those of a matrix: `m.to_array()`
([SEP-059](059-numeric-matrices.md)) takes the length from the expected type and
returns an `Err` when the matrix has another one.

A list, set, array, or map cannot hold `complex` values (`E0381`). A tuple can.

> **Accepted change, not implemented:** [SEP-095](095-complex-numbers-as-elements.md) lets a list,
> an array and the values of a map hold `complex`. Set elements and map keys still cannot.

Static arrays support these operations:

| Method | Return | Notes |
|---|---|---|
| `len()` | `int64` | returns the declared element count |
| `get(index)` | `T` | returns an element; invalid indexes trap |
| `get(index, fallback)` | `T` | the same, with `fallback` for an index that is not there ([SEP-079](079-one-rule-for-get-and-remove.md)) |
| `set(index, value)` | `None` | replaces an element; requires a mutable array |
| `contains(value)` | `bool` | `value in values`: accepts every element type that has `==` |

Arrays can also be iterated directly, with either `for value in values` or
`for index, value in values`, and through `iter(values)`. Array length is fixed;
`set` changes an element without changing the length. Array assignments,
arguments, returns, and fields of the same type share the same handle and
mutation version; a wider element type [copies the array](#implicit-conversion).
Lazy cursor values are defined by
[SEP 028, Iterator Values and Consumption](028-iterator-values-and-consumption.md).

`!` is reserved for the array literal prefix; the parser rejects `!value`
as a unary expression. See [Operators](004-operators.md).

## Lists

Lists use ordinary square brackets:

```sigil
let names: list[string] = ['Ana', 'Bia', 'Caio']
let values: list[int32] = [1, 2, 3]
let empty: list[int32] = []
let wide: list[int64] = [1, 2, 3]
let precise: list[float64] = [1.0, 2.0]
let flags: list[bool] = [true, false]
```

The annotation determines the intended element type for an empty list. The
parser accepts the literal shape; mutability and list operations are analyzer
and runtime concerns.

## Tuples

Parentheses containing a comma create a tuple. Parentheses without a comma
group an expression, except `()`, which is the empty tuple:

```sigil
let grouped = (1 + 2)
let tuple_value = (1, 2)
```

Tuple annotations distinguish variable-length homogeneous tuples from fixed
positional tuples:

```sigil
let values: tuple[int32, ...] = (1, 2, 3)
let point: tuple[int32, int32] = (10, 20)
let entry: tuple[string, int32, bool] = ('Ana', 30, true)
```

| Type form | Meaning |
|---|---|
| `tuple[int32, ...]` | Homogeneous tuple with variable length |
| `tuple[int32, int32]` | Fixed two-element tuple |
| `tuple[string, int32, bool]` | Fixed heterogeneous tuple |

`tuple[int32]` is a fixed one-element tuple. `tuple[]` is the fixed empty tuple;
their literals are `(1,)` and `()` respectively. The empty tuple cannot
initialize a homogeneous variadic `tuple[T, ...]`: write
`Option[tuple[T, ...]]` for a place that can have no elements, as in the record
field `scores: Option[tuple[int32, ...]] = None`.
A variadic tuple has `get(index)`, `get(index, fallback)`, `contains(value)`, and `in`, which work as those of a
list, and `len()`. Destructuring a variadic tuple with `(head, ...tail)` binds `tail` as
`Option[tuple[T, ...]]`: it is `None` when no elements remain and a frozen
tuple otherwise. See [SEP-033](033-surface-ergonomics.md).

### Deep Immutability

Tuples are deeply immutable. After a value is stored in a tuple:

- Tuple slots cannot be replaced, removed, or appended.
- Nested arrays, lists, sets, and maps cannot be changed through the tuple.
- Object fields reachable through a tuple element are read-only.
- The rule applies recursively to every value reachable from every element.

For example, an object remains a valid tuple element, but the tuple freezes the
object graph it contains:

```sigil
class Person:
  pub name: string

  fn new(name: string):
    self.name = name

let alice = Person('Alice')
let bob = Person('Bob')
let people: tuple[Person, ...] = (alice, bob)
```

The tuple and the `Person` value reachable through it are read-only. A mutable
binding such as `people` may be rebound to another tuple; rebinding does not
mutate or thaw the original tuple. A field update on its person or a mutation of
a nested collection is rejected by semantic analysis.

The tuple stores a frozen copy, so the program can still change the original
object, and the tuple does not see the change. A tuple literal that a pattern takes
apart at once, as in `(a, b) := (b, a)`, is never stored and makes no copies; see
[SEP-033](033-surface-ergonomics.md#tuple-literals-as-the-source).

A class that reaches itself through its fields cannot be stored in a tuple
(E0379), because the copy could have no end. A generic body that stores a `T` in a
tuple gets this error at the call that gives it such a class. The class can be
stored in every other collection, so a tree is a class with a field such as
`kids: list[Node]`. The
[persistent collections](053-persistent-collections.md#in-records-and-tuples) are
trees too, but a tuple or record can hold them, and shares them when their elements
cannot change.

A change to a frozen collection stops the program. Before it stops, the runtime
prints `cannot change a frozen list` to stderr, with `set`, `map`, or `array`
in place of `list` for the other collections.

### Shared Elements

Lists, sets, maps, and arrays hold the value itself. An object or a collection
stored in another collection is not copied, so a change made through one name is
visible through every other name:

```sigil
let groups: map[string, list[int32]] = {}
let inner: list[int32] = [1]
groups.set('x', inner)
inner.append(2)
groups.get('x', []).append(3)
print(groups)                # {x: [1, 2, 3]}

let account = Account(10)
let accounts = [account]
accounts.get(0).deposit(5)
print(accounts.get(0) is account)   # true
print(account.balance)              # 15
```

The rule covers collection literals, `append`, `insert`, `set`, `get`, `pop`,
`remove`, the lists that `values()` returns, `for` loop variables, and iterator
items, including the `value` of a map `Entry`. It also covers what is inside an
`Option`, a `Result`, or a union, and objects seen through a protocol or a base
class.

- `==` between objects, `contains`, sets, and map keys compare objects by
  identity, or with the method `equals` of their class
  ([SEP-058](058-core-protocols.md#rules-for-a-class)). A stored object is the same
  object, so `items.contains(account)` is true. Changing a key does not lose its
  entry, unless the class has a `hash` that gives another number after the change.
- Storing an object again, as in `items.set(0, items.get(0))`, changes nothing and
  does not invalidate an iterator.
- An object can now be reached from itself, for example `node.kids.append(node)`.
  Memory is counted, so such a cycle is not released before the program ends.

A tuple or a record stores a frozen copy of each nested object or collection.
Building it never freezes what the program still holds, and a value read back from
it stays frozen: a write to such an object, or to an object that it holds, stops
the program with `cannot change a frozen object` and the position of the write. This is
also true when the object is seen through a protocol, which gives no position, or is
put in another list.

A junction copies its members too, so it does not follow later changes to the
originals. Its copies are its own: their fields can change through the junction, but
a list, set, map or array in such a field is frozen
([SEP-019](019-junctions.md)).

A junction accepts a class that can reach itself, such as a class with a
`list[Self]`. If one of its objects does reach itself, the copy has no end and the
program stops with `Cyclic class snapshot`.

Until 2026-12-23, objects and arrays were copied when stored and when read, so
`items.get(0).deposit(5)` changed a copy that nobody kept.

## Sets

Sets use braces without key separators:

```sigil
let ids: set[int32] = {10, 20, 30}
let tags: set[string] = {'sigil', 'language', 'parser'}
let empty: set[string] = {}
```

Element types must be hashable, as the keys of a map: a value that can change
after it is added, such as a list, a set or a map, would no longer be found, also
inside a tuple or a record. `set[list[int32]]` is an error. A set keeps one copy of each value, in the order
in which the values were first added; a repeated value in a literal has no
effect. Direct and lazy iteration use this order, so refactoring a loop does not
silently change observable output.

| Method | Return | Notes |
|---|---|---|
| `len()` | `int64` | returns the current element count |
| `contains(value)` | `bool` | reports whether the set has `value` |
| `add(value)` | `bool` | adds `value` at the end; `true` when it was not in the set |
| `remove(value)` | `bool` | removes `value`; `true` when it was in the set |
| `clear()` | `None` | removes every element |

`remove` keeps the order of the other elements. The methods that change a set
trap when the set is frozen. `add` of a present value, `remove` of an absent one,
and `clear` of an empty set keep [active iterators](#iterator-invalidation)
valid. See [`08f-set-methods.sl`](../examples/02-intermediate/08f-set-methods.sl).

## Maps

Maps use braces with a colon between each key and value:

```sigil
let users: map[int32, string] = {
  1: 'Ana',
  2: 'Bia',
}

let scores: map[string, int32] = {
  'ana': 10,
  'bia': 20,
}

let empty: map[string, int32] = {}
```

The key and value types are independent, and every storable value type is
supported. Key types must be hashable. Each key occurs once; when a literal
repeats a key, the last value is kept. A map keeps the order in which its keys
were first added. The methods are documented under
[Map operations](#map-operations). `for key in m` visits the keys and
`for key, value in m` the entries, in insertion order
([SEP-006](006-control-flow.md#for)). Lazy map iteration, with `iter(m)` or in a
pipeline, yields immutable `Entry[K, V]` values in the same order under SEP 028.

### Hash index

Sets and maps find a value through an index of hashes. The hash there depends on a
secret that each process draws from the system at its start, so that nobody can send
keys, for example the names of a JSON object, that all share one place of the index and
make each search read all of them. Text goes through SipHash-1-3, and numbers, tuples and
records through a multiplication with parts of the secret. The order of a set and of a
map is the order of insertion, so a program does not see the secret, and
`hash(x)` ([SEP-058](058-core-protocols.md)) does not use it.

The secret does not reach a `hash` method of a class, also one of
`@derive(Hashable)`. It gives a number that the class can keep, so it is the same in every
run: objects whose methods give one number share one place. `PersistentMap` and
`PersistentSet` use `hash(x)` first, and the hash with the secret for keys that share all
of it ([SEP-053](053-persistent-collections.md#what-is-sigil-and-what-is-native)).

### Iterator invalidation

Mutable collections maintain a mutation version for active iterators. Any
observable mutation invalidates an iterator before its next pull, including
element or value replacement, insertion, removal, clear, rehash, and
compaction. A no-op operation that leaves the collection unchanged does not
advance the version. The resulting failure is a `PipelineError`, not normal
exhaustion; see SEP 028 and SEP 029.

An invalidated iterator enters a sticky failure state. Every later pull through
any alias returns the same `source_mutated` error; it never resumes and never
converts the error into exhaustion. Values pulled from a deeply immutable tuple
retain the tuple's read-only/frozen reachability guarantees and cannot be used
to mutate nested collections.

## List operations

| Method | Return | Notes |
|---|---|---|
| `append(value)` | `None` | adds `value` to the end of the list |
| `len()` | `int64` | returns the current element count |
| `get(index)` | `T` | returns the element at `index`; an invalid index traps |
| `get(index, fallback)` | `T` | the same, with `fallback` for an index that is not there ([SEP-079](079-one-rule-for-get-and-remove.md)) |
| `set(index, value)` | `None` | replaces the element at `index`; an invalid index traps |
| `insert(index, value)` | `None` | adds `value` before `index`; accepts `0` to `len()` and traps for other indexes |
| `remove(index)` | `T` | removes and returns the element at `index`; an invalid index traps |
| `pop()` | `Option[T]` | removes and returns the last element; `None` when the list is empty |
| `contains(value)` | `bool` | accepts the same element types as `array.contains` |
| `sort()` | `None` | sorts in place, in ascending order; equal elements keep their order |
| `reverse()` | `None` | reverses the elements in place |
| `clear()` | `None` | removes every element |

`index` is an `int64`. Every element type that a list can store is supported,
with two exceptions. `contains` needs elements with `==`, so it rejects the handles
of tasks, files and connections. It accepts what `value in items` accepts, also
tuples, `Option` values and other collections. `sort` accepts
`byte`, `int8`, `int32`, `int64`, `float32`, `float64`, `char`,
`string`, tuples of them, and classes with `compare`
([SEP-058](058-core-protocols.md#order)); other element types are an analyzer error. `char` and `string` sort by
code point. In a floating-point list, NaN values come after all numbers.

The methods that change a list trap when the list is frozen, which is the case
for a list reachable through a tuple. A list read from another collection is
not frozen; see [Shared Elements](#shared-elements). `set` with an equal value, and `sort`,
`reverse`, or `clear` on a list that already has the resulting elements, do not
change the list and so keep its [active iterators](#iterator-invalidation)
valid.

The runtime source is `src/runtime/lists.c`. See
[`08e-list-methods.sl`](../examples/02-intermediate/08e-list-methods.sl).

```sigil
let values: list[int32] = [3, 1, 2]
values.append(4)
values.sort()
print(values)                # [1, 2, 3, 4]
print(values.remove(0))      # 1
print(values.pop() ?? 0)     # 4
print(values.len())          # 2
```

## Map operations

| Method | Return | Notes |
|---|---|---|
| `get(key, fallback)` | `V` | returns the value of `key`, or `fallback` when the key is absent |
| `get(key)` | `Option[V]` | the value of `key`, or `None` ([SEP-079](079-one-rule-for-get-and-remove.md)). When `V` is an `Option`, the result is a `V`: one `None` for both |
| `set(key, value)` | `None` | stores `value` under `key`; a present key keeps its position |
| `contains(key)` | `bool` | reports whether the map has `key`; same as `key in map` |
| `contains(value, by=MapPart.Value)` | `bool` | reports whether some entry has a value equal to `value` |
| `remove(key)` | `Option[V]` | removes `key` and returns its value; `None` when the key is absent |
| `keys()` | `list[K]` | returns a new list with the keys, in insertion order |
| `values()` | `list[V]` | returns a new list with the values, in insertion order |
| `len()` | `int64` | returns the current entry count |
| `clear()` | `None` | removes every entry |

`keys` and `values` copy the entries that exist when they run, so a later change
of the map does not change the lists, and a loop over `keys()` can change the
map. `remove` keeps the order of the other entries. Its time does not grow with the
map, also when a program removes the first entry again and again: it leaves a hole,
and the holes close together, when they are more than half of the storage or when
an operation reads every entry, such as `keys`. A loop steps over them, and closes
them when it passed so many positions that closing costs no more. A set does the same.

`contains` takes a second parameter, `by`, of type `MapPart`, an enum that every
module sees without an import. Its argument must be written as `MapPart.Key` (the
default) or `MapPart.Value`, by name or by position, because it chooses the needle
type and the search at compile time; any other argument, including a variable or a
constant, is error `E0344`. A type of the module with the name `MapPart` hides the
enum, and that module can search only the keys. The needle has type `K`, or `V` with `by=MapPart.Value`, and is converted as an argument
of that type. The first parameter is named `key` or `value` to match. `in` and
`not in` on a map test keys only, as `contains(key)` does. A search by key uses
the hash index; a search by value compares every value in insertion order.

The methods that change a map trap when the map is frozen. `set` with an equal
value, `remove` of an absent key, and `clear` of an empty map keep
[active iterators](#iterator-invalidation) valid. The runtime source is
`src/runtime/maps.c`. See
[`08g-map-methods.sl`](../examples/02-intermediate/08g-map-methods.sl).

```sigil
let counts: map[string, int32] = {'ana': 1, 'bia': 2}
counts.set('caio', 3)
print(counts.get('caio', 0))       # 3
print(counts.get('zzz', 0))        # 0 (fallback)
print(counts.get('zzz'))           # None

let nicknames: map[string, Option[string]] = {'caio': 'Cacá', 'bia': None}
print(nicknames.get('caio'))       # Cacá
print(nicknames.get('zzz'))        # None
print(counts.remove('ana') ?? 0)   # 1
print(counts.keys())               # [bia, caio]
```

## Implicit Conversion

A collection can be used where a collection of the same form with a wider
element type is expected, such as a `list[int32]` value for a `list[int64]`
parameter. The elements must be assignable to the new element type.

Collections store their elements inline, so the two types have different
storage. The compiler therefore builds a new collection and converts each
element:

```sigil
fn main() -> None:
    let small: list[int32] = [3, 4]
    let wide: list[int64] = small
    small.append(5)
    print(wide)
    print(small)
```

This prints `[3, 4]` and then `[3, 4, 5]`. After the conversion, a change to one
collection is not visible through the other.

- A value of the same type is not converted. The new name is an alias, and
  changes are visible through both names.
- The rule applies wherever a value meets a declared type: bindings,
  assignments, arguments, results, fields, collection elements, `Option`,
  `Result`, and union payloads, ternary and match results, and the values of
  `perform`, `resume`, and `abort`.
- A conversion that can merge map keys or set elements is an error. `float64`
  cannot hold every `int64`, and `float32` cannot hold every `int32` or `int64`,
  so a `set[int64]` is not accepted as a `set[float64]`, and an `int64` variable
  is not accepted as a key of a `map[float64, V]`. Convert each key with an
  explicit cast. Map values and list elements have no such limit.
- A converted `Iterator` reads from the original one and converts each item when
  it is requested. The two share one position, and nothing is copied in advance.
- The rule is recursive. Nested collections, tuple elements, and the fields of
  a generic record are converted too.
- Class elements are not duplicated. A `list[Dog]` converted to `list[Animal]`
  is a new list that holds the same objects.
- A read-only collection stays read-only after the conversion.
- Each conversion of a collection takes time and memory proportional to the number
  of elements.
- A collection literal is built directly in the declared type, without a copy.
- A single number written to a collection is widened to the element type, in a
  literal or through `append`, `set`, `get`, and `contains`.

## Nested Generics

Collection types can be nested:

```sigil
let matrix: list[array[int32, 2]] = [
  ![1, 2],
  ![3, 4],
]

let groups: map[string, list[int32]] = {
  'odd': [1, 3, 5],
  'even': [2, 4, 6],
}
```

## Empty and Ambiguous Literals

An empty `{}` has no syntax-level information that distinguishes a set from a
map. When nothing around it decides, use an annotation:

```sigil
let empty_set: set[int32] = {}
let empty_map: map[int32, string] = {}
```

An empty `{}` or `[]` takes the type that its position declares: a variable or
`Option` annotation, a parameter or its default, a return type, an element or
map value slot of an outer literal, or a method argument such as the fallback
of `map.get`:

```sigil
let tables: map[string, map[string, int32]] = {'a': {}}
print(tables.get('b', {}))   # {}
```

A colon inside an entry selects the map shape. Without a colon, the shape is a
set literal.

A literal takes the type that its place declares. In a `Union`, that is the member with the
form of the literal, so `[1, None]` is a `list[Option[int32]]` in a
`Union[list[Option[int32]], string]`. When several members have this form, the elements
decide. A literal that fits two of them and gets no type of its own, such as `[]` or
`[1, None]`, is an error that names both.

Without a declared type, an empty literal takes the type of the values beside it.
The order does not matter, and the rule reaches into nested literals:

| Place | Example | Type |
|---|---|---|
| Arms of a `match` or a ternary | `n == 1 ? [] : [n]` | `list[int32]` |
| Elements of a literal | `[[1], []]`, `{'a': {}, 'b': {1}}` | `list[list[int32]]`, `map[string, set[int32]]` |
| Fallback chain of `??` | `(n == 1 ? None : []) ?? [1]` | `list[int32]` |
| Operands of `==` and `!=` | `values == []` | the type of `values`, or of the member that an `Option` or a union has for it |
| The literal after `in` and `not in` | `id in [1, 4]` for an `int64` | `list[int64]` |
| Arguments of one generic call, fields of one generic record | `pick({}, {'a': 1})` for `fn pick[A](a: A, b: A)` | `map[string, int32]` |

Beside `==`, `!=` and `in`, this is not only for empty literals. Any list, set, map, array,
tuple or generic record or enum literal takes the type that it would have in a declaration of the
other side: `rates == [1, 0.5]` for a `list[float64]`, `order == {'id': 7, 'note': None}` for a
`map[string, Json]`. After `in`, this happens only when the literal cannot be searched with
its own type, so `small in [1, 300]` stays valid for an `int8`. A tuple literal after `in` is a
`tuple[T, ...]`, so `id in (1, 4)` is the same test as `id in [1, 4]`. `id in []` is false. A condition of a refinement
is no part of the type here: a literal that breaks it is not equal, and no error. Two
variables of different element types are still an error.

A literal of a generic record takes part too: `n == 1 ? G { v: [] } : G { v: [1] }`
is a `G[int32]`. `{}` becomes a map or a set to match the other value. When the other arms have
several list types, as in `['a']`, `[1]`, and `[]`, none is a better guess.

An arm that is the literal `None` makes the result an `Option` of the other
arms: `n == 1 ? None : 5` is an `Option[int32]`. This holds for arms only.
When one of them is an `Option` already, `None` is an empty value of that one:
`'a'`, a value of type `Option[int32]`, and `None` give
`Union[Option[int32], string]`. `None` as an element of a list, set, or map
needs a declared type, unless another element is an `Option`.

Arms and elements of several types get one type, in the same way for every order:

1. When all of them are numbers, they become the widest one.
2. Otherwise, a type that converts to another one of them is left out: an `int32`
   beside an `int64` or an `Option[int32]`, a class beside its base class, or a union whose members all
   convert to the other types.
3. The types that remain form a union. A union among them adds its members as
   they are. A float does not hold every value of an integer of the same size or
   more, so `'a'`, an `int64`, and a `float64` give `Union[float64, int64, string]`. The same
   holds for the parts of an `Option`, a tuple, or a collection.

This is the rule for the values of one literal, one `match`, or one ternary. A
ternary inside another one has a type of its own first, which then takes part.

So `'a'`, `5`, and an `int64` give `Union[int64, string]`, and `'a'`, `None`, and
an `Option[int32]` give `Union[Option[int32], string]`. A declared type decides
first: in a `list[Union[int32, int64, string]]`, the `5` stays an `int32`.

A literal that gets no type this way is error `E0373`:

```sigil
let a = []                    # Cannot infer the type of 'a' from an empty literal
let b = n == 1 ? {} : {}      # the same for 'b'
print([])                     # Cannot infer the type of '[]'
```

[`08h-empty-literals.sl`](../examples/02-intermediate/08h-empty-literals.sl)
shows these rules.

## See Also

- [Primitive types](003-primitive-types.md) for element types.
- [Variables](002-variables.md) for annotated declarations.
- [Ranges](010-ranges.md) for iterable range values.
- [Iterator Values and Consumption](028-iterator-values-and-consumption.md)
- [Lazy Pipeline Operations](029-lazy-pipeline-operations.md)

## Revision history

### Update — 2026-12-28

- Indexed collections under both fundamentals and collections. Linked iterators,
  persistent collections and additional containers.

### Update — 2026-12-30

- Linked the accepted complex element change of SEP-095.
