---
sep: 053
status: implemented
proposed: 2026-12-19
approved: 2026-12-23
implemented: 2026-12-24
superseded-by:
categories: [collections, memory]
depends-on: [009, 021]
related: [045, 058]
---

# Persistent Collections

> **Status:** implemented: `PersistentVector`, `PersistentMap`, and `PersistentSet`,
> with `==`, hashing, use in records, and updates in place of a version that nothing
> else holds. Extends [SEP-042](042-standard-library-modules.md) with a new module, `std.data.collections`.

**Guide:** [`std.data.collections`](../lang/std/data/collections.md). **Example:** [`23-persistent-collections.sl`](../examples/02-intermediate/23-persistent-collections.sl).

## Motivation

Sigil's collections ([SEP-009](009-collections.md)) are mutable and shared
by handle: a list passed to a function can be changed by it, and the caller
sees the change. Code that wants an unchanged copy must copy the whole list.
Records freeze collections on construction ([SEP-016](016-records.md)), so
"change one element of a record's list" means rebuilding the list.

Persistent collections return a new version on every update and leave the
old version intact. They share almost all structure between versions, so an
update costs O(log n) instead of O(n):

```sigil
from std.data.collections import PersistentVector

let original = PersistentVector[int64]([10, 20, 30])
let updated = original.set(1, 99)
let extended = updated.append(40)

print(original.to_list())      # [10, 20, 30]
print(updated.to_list())       # [10, 99, 30]
print(extended.to_list())      # [10, 99, 30, 40]
```

They suit undo histories, snapshots of state, values passed into pure
functions ([SEP-046](046-pure-functions.md)) that must not be mutated, and
values sent between workers ([SEP-045](045-workers-and-isolates.md)).

## Syntax

No new syntax. `std.data.collections` is an ordinary `std` module, imported with
the forms of [SEP-013](013-modules.md) and SEP-042.

## Semantics

### Types

| Type | Structure | Update cost |
|---|---|---|
| `PersistentVector[T]` | 32-way vector trie with a tail buffer | `get`, `set`, `append`, `pop`: O(log32 n) |
| `PersistentMap[K, V]` | hash array mapped trie (HAMT) | `get`, `set`, `remove`: O(log32 n) expected |
| `PersistentSet[T]` | HAMT with unit values | `contains`, `add`, `remove`: O(log32 n) expected |

Keys of `PersistentMap` and elements of `PersistentSet` must be hashable,
with the rules of `map` and `set` (SEP-009).

### API sketch

Each type has the method names of its mutable counterpart (SEP-009). Reading
methods work the same. Updating methods return a new version instead of
changing the receiver:

```text
PersistentVector[T]
  new(items: list[T])         len() -> int64        get(i) -> T
  set(i, x) -> PersistentVector[T]                  append(x) -> PersistentVector[T]
  last() -> Option[T]         pop() -> PersistentVector[T]
  to_list() -> list[T]        iter() -> Iterator[T]
  contains(x) -> bool         reversed() -> Iterator[T]

PersistentMap[K, V]
  new(items: map[K, V])       len() -> int64        get(k) -> Option[V]
  set(k, v) -> PersistentMap[K, V]                  remove(k) -> PersistentMap[K, V]
  contains(k) -> bool         to_map() -> map[K, V] iter() -> Iterator[Entry[K, V]]

PersistentSet[T]
  new(items: set[T])          len() -> int64        contains(x) -> bool
  add(x) -> PersistentSet[T]  remove(x) -> PersistentSet[T]
  to_set() -> set[T]          iter() -> Iterator[T]
```

`pop` drops the last element and returns the shorter version; read the element
with `last` first. `pop` on an empty vector returns an empty vector. `remove` of a
missing key and `add` of a present value return the receiver. A map and a set
iterate in the order of the hashes, which is not part of the contract. Since the
types have `len(self)`, `len(v)` works too.

An invalid index traps, as for lists: `Runtime error: PersistentVector.get: index
3 out of range for length 3`, with exit status 1. Every method is pure (SEP-046): it
reads its receiver and returns a new value.

`iter()` is a generator ([SEP-041](041-generators-and-yield.md)), so the
types work with `for`, `transform`, `|>`, and `[...v]` directly
([SEP-058](058-core-protocols.md#iteration)). `PersistentVector[T]` is a `Sequence[T]`,
and `PersistentSet[T]` a `Collection[T]`.
Because a version never changes, iteration never reports `source_mutated`.

### Structural sharing and ownership

Nodes are immutable once published. Only a constructor fills nodes in place, before
anything else can refer to them, and an [update in place](#updates-in-place) changes
nodes that nothing else can refer to any more. Any other update copies the path from the root
to the changed leaf (about log32 n nodes) and shares every other node with
the old version. Nodes are reference counted by the existing ownership
runtime; a node is freed when no version refers to it. Since a node never
points to a newer node, versions cannot form cycles, and reference counting
reclaims everything.

### Updates in place

In `x := x.append(v)` the assignment drops the old version. When `x` is its only
holder, that version would be freed as soon as `append` returns, so the update
changes it instead of copying a path. There is no syntax for it, and the results are
the same. Only the time of the program and the number of calls of the `hash` and `equals`
of a key can differ, so no program should depend on that number:

```sigil
from std.data.collections import PersistentVector

fn squares(count: int64) -> PersistentVector[int64]:
    let found = PersistentVector[int64]([])
    for i in range(count):
        found := found.append(i * i)
    return found
```

It applies to `append`, `set`, and `pop` of a vector, `set` and `remove` of a map,
and `add` and `remove` of a set, when the receiver is the variable or the field that
the assignment replaces: `x := x.set(...)` or `self.items := self.items.append(...)`.

The decision is made at run time, from the reference count. Each variable, parameter,
field, element, closure, and frame of a suspended effect counts as a holder, so a second
name, a version kept in a record, the caller of a function, or a second `resume` makes
the update copy. A worker has collections of its own. These cases always copy:

- a frozen copy in a record or a tuple, and the first update of a value taken from one;
- an object of a subclass, which can have its own version of the method;
- a map or a set in a field or a module variable, when the hash or the equality of its
  keys can be code of the program. That code could take a reference to the old version
  in the middle of the update. It cannot reach a local variable.

A collection that nothing else holds can still share nodes with other versions. Each
node and each of its lists on the path is changed when only this collection holds it,
and copied otherwise.

### Element mutability

Persistence is shallow. A `PersistentVector[list[int32]]` keeps the same
list handles across versions; mutating one of those lists through any alias
is visible in every version that contains it. Elements are not frozen or
copied. Use records, strings, scalars, or other persistent collections as
elements for full immutability.

### In records and tuples

A persistent collection can be a field of a record or of an enum variant
([SEP-049](049-sum-types.md)), an element of a tuple, and a
member of an `Option`, `Result`, or union in them. A record is the usual way to keep
the state of a program:

```sigil
record State:
    stock: PersistentMap[string, int32]
    log: PersistentVector[string]

fn sell(state: State, name: string) -> State:
    let left = state.stock.get(name, 0) - 1
    return State { stock: state.stock.set(name, left), log: state.log.append(name) }
```

Tuples and records keep a frozen copy of what they hold
([SEP-009](009-collections.md#shared-elements)). For a persistent collection:

- **Elements that cannot change** (numbers, strings, records, enums, tuples, and persistent
  collections, `Option`, `Result`, and unions of them): the copy is the collection
  itself. Storing it takes constant time.
- **Elements that can change** (lists, sets, maps, arrays, objects, and protocol
  values): the copy has nodes and elements of its own, and all of them are frozen.
  It costs as much as the copy of a list. The collection that the program holds
  stays as it was. A copy of a frozen copy is the same object again.

An update of a frozen copy works, since it builds new nodes. The elements that it
takes from the copy stay frozen.

The elements follow the rules for a list in the same place: a record field cannot
hold a `PersistentVector[Person]` (E0381), as it cannot hold a `list[Person]`, and a
record or class that contains itself through a persistent collection is E0379. The
error names that record or class. An enum can contain itself, so a tree is an enum
with a field such as `kids: PersistentVector[Tree]`.

The compiler knows that the classes of `std.data.collections` are persistent, because no
code of the module changes an object that two holders can reach. There is no syntax for it,
and a class of the program with the same shape gets the usual rules. So does a
subclass: a copy of one of its objects is always a new object, because the fields that
it adds can change.

### Equality and printing

`==` compares the content, as for lists, and calls `equals`: the size, and each element
or entry with the `==` of its type. So a collection of collections and a record with
one also compare by content. `is` compares identity. An object with NaN in it is not
equal to itself, as for a list.

A persistent collection can be a map key or a set element when its elements (keys and
values of a map) can: a `PersistentVector[list[int32]]` is not hashable (E0305). Two
equal collections have the same hash, whatever updates made them.

The text of one is the name of its type, as for a class without `to_string`
([SEP-058](058-core-protocols.md)); print `to_list()` instead. A `to_string` in the
class would be compiled for every element type ([SEP-021](021-generics.md)), and
an element whose own `to_string` has an effect has no text there.

### What is Sigil and what is native

Following SEP-042's rule "prefer Sigil code", the algorithms are written in
`src/std/data/collections.sl` as generic classes ([SEP-021](021-generics.md)):
trie descent, path copying, and HAMT bitmap indexing. Each
node holds its children in a list. It changes only in an [update in place](#updates-in-place),
when nothing else can see the node.

`PersistentVector` needs a private native, `index_error`, which stops the
program with the message of an invalid list index. The other types need four:

| Native | Lowering | Why |
|---|---|---|
| `popcount(bits: int64) -> int64` | `llvm.ctpop.i64` | HAMT child index from a bitmap; `int64` keeps bit 31 away from the sign |
| `hash_of[T](value: T) -> int64` | runtime type-ops hash | HAMT needs the hash of `hash(x)`, without the secret of `map` and `set` |
| `secret_hash_of[T](value: T) -> int64` | the same, with the secret | the levels below the bits of the first hash |
| `values_equal[T](a: T, b: T) -> bool` | runtime type-ops equality | key comparison inside a generic body without a protocol bound |

Updates in place need three more, which read a reference count: `object_held_once`,
`list_held_once`, and `item_held_once`.

`hash_of` and `values_equal` take type parameters. SEP-042 forbids that for
natives; SEP-045 made an exception for `std.concurrent.worker`, whose lowering receives
the type-ops descriptor of each type argument. This SEP asks for the same
exception for these two natives. All natives of the module are private to it.

Five bits of the hash choose a child at each level. That hash is public and the same in
every run, so the order of the entries is, too. But anybody can choose texts or tuples
that share all 64 bits of it, for example as the names in a request. So from level 13 on,
the tree uses the bits of a second hash, which depends on the secret of the process
([SEP-009](009-collections.md#hash-index)). It is computed only for a key that reaches
these levels. Such a crowd has a tree of its own, at the end of a path of 13 nodes, and
its order differs from run to run. Without the second hash all of it shared one node,
which was searched from start to end: 3,000 chosen keys took 0.9 s to add, and now 0.03 s.

Objects whose `hash` method gives one number also have one second hash. They share a node
at level 26, which is searched from start to end, as in a `map`.
`PersistentSet[T]` wraps a `PersistentMap[T, bool]`.

If benchmarks show that class nodes in Sigil are too slow, nodes can move to
a C helper in `src/runtime/` later without changing the API.

### Workers

A node that two versions can see never changes, so a future worker transfer
([SEP-045](045-workers-and-isolates.md)) could share nodes instead of copying,
if their elements are also transferable. It would have to keep updates in place
off shared nodes. That is a later optimization; v1 copies like any other value.

### Verification

The collections are ordinary Sigil code, so contracts
([SEP-047](047-design-by-contract.md)) can state their API: `ensures
result.len() == self.len() + 1` on `append`. Proving the trie algorithms
themselves correct under [SEP-055](055-static-verification.md) is outside
its v1 fragment (heap-allocated classes); the contracts are checked at run
time.

## Dependencies

- [SEP-042](042-standard-library-modules.md): module layout and natives.
  Required, with the type-parameter exception for two natives.
- [SEP-021](021-generics.md): generic classes.
- [SEP-041](041-generators-and-yield.md): `iter()`.
- [SEP-058](058-core-protocols.md#cloning): `clone(v)` is `v` itself, or a collection with
  clones of the elements when those can change.
- [SEP-046](046-pure-functions.md): pure methods. Optional; the module works
  without `pure`, which only documents and checks it.

Optional: [SEP-055](055-static-verification.md); see above.

## Phasing

1. **MVP:** `PersistentVector` in Sigil, with `equals`, `to_list`, and `iter`.
   Benchmarks against `list` copies.
2. `PersistentMap` and `PersistentSet` with `popcount`, `hash_of`, and
   `values_equal`.
3. Many updates without a version for each of them, if benchmarks need it. They
   do, and [updates in place](#updates-in-place) give it without a new API.
4. Structural `==` and hashing by the compiler, and use in records and tuples.

This module can be built in parallel with the rest of the series: it needs
no language change.

## Alternatives considered

- **Make the builtin collections persistent.** Rejected: it changes the
  meaning and cost of every program, and mutable collections are the right
  default for most loops.
- **Copy-on-write lists.** Cheaper to add, but an update still copies O(n)
  once per version. Persistent structures make each version cheap.
- **All in C.** Faster from day one, but SEP-042 prefers Sigil code; the C
  runtime would need generic element handling for every type. Kept as an
  optimization behind the same API.
- **Deep immutability of elements.** Rejected: it would force a deep copy or
  freeze of every element on insertion, which is what records already do.

- **`PersistentVector.build(...)`, a builder with in-place updates before publish.** The
  first plan for a run of updates. It adds a second API for each type, and a program
  gains nothing until it is rewritten. Updates in place speed up the loops that
  programs have, also in pure functions, and nothing can keep a builder after its end.

## Benchmarks

Microseconds of processor time for `n` operations with `int64` values, the fastest of
three runs with `--optimize`. The machine, a desktop with 12 threads, was busy (a load of
17 to 21), so read the ratios and not the numbers. `set` replaces values in a scattered order, on a
collection that nothing else holds. "Before" copies a path for each update.

| Updates | n | Before | In place | Constructor | Builtin |
|---|---:|---:|---:|---:|---:|
| vector `append` | 1,000 | 4,378 | 717 | 336 | 259 |
| vector `append` | 100,000 | 181,274 | 27,171 | 11,874 | 7,592 |
| vector `append` | 1,000,000 | 1,197,253 | 276,395 | 92,359 | 52,659 |
| vector `set` | 1,000 | 9,917 | 994 | 336 | 86 |
| vector `set` | 100,000 | 690,844 | 59,107 | 11,874 | 5,607 |
| vector `set` | 1,000,000 | 7,272,396 | 783,310 | 92,359 | 117,111 |
| map `set`, new keys | 1,000 | 13,622 | 2,158 | 3,533 | 601 |
| map `set`, new keys | 100,000 | 1,014,724 | 210,676 | 233,563 | 31,422 |
| map `set`, new keys | 1,000,000 | 11,892,155 | 1,171,498 | 1,962,164 | 349,676 |
| map `set`, known keys | 1,000 | 12,626 | 1,912 | 3,533 | 601 |
| map `set`, known keys | 100,000 | 1,089,848 | 172,182 | 233,563 | 31,422 |
| map `set`, known keys | 1,000,000 | 20,096,575 | 1,725,739 | 1,962,164 | 349,676 |
| map `remove` | 1,000 | 13,232 | 3,108 | 3,533 |  |
| map `remove` | 100,000 | 1,023,838 | 276,969 | 233,563 |  |
| map `remove` | 1,000,000 | 11,158,029 | 2,487,614 | 1,962,164 |  |
| set `add` | 1,000 | 18,109 | 3,172 | 3,945 | 425 |
| set `add` | 100,000 | 1,139,727 | 269,091 | 242,090 | 21,251 |
| set `add` | 1,000,000 | 12,687,089 | 1,594,350 | 1,952,088 | 272,547 |

A profile of the copying updates of the vector and the map says where the time went:
about 60% copied nodes, most of it counting one more reference for each child, about 30%
allocated and freed them, and less than 5% hashed and compared keys. Reuse removes the
first two. What is left for `set` on a large vector is the way to a scattered element.

The table has one version at a time. `tests/benchmarks/persistent_versions` compares versions that
are kept with clones of a list: the vector wins, in time and memory, while a version changes
less than about one element in a hundred.

## Decisions

Settled when the SEP was accepted (2026-12-23):

- **Methods first.** Structural `==` and hashing by the compiler came after the first
  phases, with the use in records: a record compares its fields by content.
- **No literal.** `PersistentVector[int32]([1, 2])` is long but clear, and rare
  next to updates.
- **Nodes keep their children in lists.** A node has up to 32 children, and a
  fixed `array` would reserve all of them. The lists are not frozen at run time:
  freezing copies the value into a snapshot ([SEP-009](009-collections.md)), which
  would copy the subtrees and freeze the elements. The node class is private, so
  only `std.data.collections` can reach them.
- **No `PersistentList`.** `PersistentVector` covers its uses, and a cons list
  can be added later without a change to the others.
- **`set` and `get(k, fallback)` on maps**, not `put`: the
  names and signatures are those of `map`.
- **`iter` of a map gives `Entry[K, V]`**, as `map` does. A tuple would hold a
  frozen copy of the value ([SEP-009](009-collections.md)), so a list in the map
  could not be changed through it.
- **No set algebra in v1.** The builtin `set` has none; both should gain it
  together.

## Status

All phases are complete, in `src/std/data/collections.sl` and
`src/codegen/typeops/persistent.py`.
Sharing of nodes relies on lists that hold objects themselves, not copies
(SEP-009).

## See also

- [Standard Library Modules](042-standard-library-modules.md)
- [Collections](009-collections.md)
- [Generators and Yield](041-generators-and-yield.md)
- [Workers and Isolates](045-workers-and-isolates.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Linked persistent collections to collection types, generics and worker isolation.

### Update — 2026-12-30

- Stated node immutability for shared nodes, so that it agrees with updates in place.
