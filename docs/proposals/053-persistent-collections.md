---
sep: 053
status: partial
proposed: 2026-12-19
approved: 2026-12-23
implemented:
superseded-by:
---

# Persistent Collections

> **Status:** partial. `PersistentVector`, `PersistentMap`, and `PersistentSet`
> are implemented, with `==`, hashing, and use in records; batch building is not. Extends
> [SEP-042](042-standard-library-modules.md) with a new module, `std.collections`.

**Guide:** [`std.collections`](../lang/std/collections.md). **Example:** [`23-persistent-collections.sl`](../examples/02-intermediate/23-persistent-collections.sl).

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
from std.collections import PersistentVector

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

No new syntax. `std.collections` is an ordinary `std` module, imported with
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
  new(items: map[K, V])       len() -> int64        get(k, fallback) -> V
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
anything else can refer to them. An update copies the path from the root
to the changed leaf (about log32 n nodes) and shares every other node with
the old version. Nodes are reference counted by the existing ownership
runtime; a node is freed when no version refers to it. Since a node never
points to a newer node, versions cannot form cycles, and reference counting
reclaims everything.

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

The compiler knows that the classes of `std.collections` are persistent, because no
code of the module changes an object after it is built. There is no syntax for it,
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
`src/std/collections.sl` as generic classes ([SEP-021](021-generics.md)):
trie descent, path copying, and HAMT bitmap indexing. Each
node holds its children in a list that no code changes after the node is built.

`PersistentVector` needs one private native, `index_error`, which stops the
program with the message of an invalid list index. The other types need three:

| Native | Lowering | Why |
|---|---|---|
| `popcount(bits: int64) -> int64` | `llvm.ctpop.i64` | HAMT child index from a bitmap; `int64` keeps bit 31 away from the sign |
| `hash_of[T](value: T) -> int64` | runtime type-ops hash | HAMT needs the hash that `map` and `set` already use |
| `values_equal[T](a: T, b: T) -> bool` | runtime type-ops equality | key comparison inside a generic body without a protocol bound |

`hash_of` and `values_equal` take type parameters. SEP-042 forbids that for
natives; SEP-045 made an exception for `std.worker`, whose lowering receives
the type-ops descriptor of each type argument. This SEP asks for the same
exception for these two natives. All natives of the module are private to it.

Five bits of the hash choose a child at each level. Keys whose hashes are equal
in all 64 bits share one node at level 13, which is searched from start to end.
`PersistentSet[T]` wraps a `PersistentMap[T, bool]`.

If benchmarks show that class nodes in Sigil are too slow, nodes can move to
a C helper in `src/runtime/` later without changing the API.

### Workers

A persistent collection's nodes never change, so a future worker transfer
([SEP-045](045-workers-and-isolates.md)) could share them instead of copying,
if their elements are also transferable. That is a later optimization; v1
copies like any other value.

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
3. Transient batch building (`PersistentVector.build(...)` with in-place
   updates before publish), if benchmarks need it.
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
  only `std.collections` can reach them.
- **No `PersistentList`.** `PersistentVector` covers its uses, and a cons list
  can be added later without a change to the others.
- **`set` and `get(k, fallback)` on maps**, not `put` and an `Option`: the
  names and signatures are those of `map`.
- **`iter` of a map gives `Entry[K, V]`**, as `map` does. A tuple would hold a
  frozen copy of the value ([SEP-009](009-collections.md)), so a list in the map
  could not be changed through it.
- **No set algebra in v1.** The builtin `set` has none; both should gain it
  together.

## Status

Phases 1, 2, and 4 are complete, in `src/std/collections.sl` and
`src/codegen/typeops/persistent.py`.
Sharing of nodes relies on lists that hold objects themselves, not copies
(SEP-009).

Remaining: transient building (phase 3) for a run of updates, if benchmarks need
it. The constructors already build in place.

## See also

- [Standard Library Modules](042-standard-library-modules.md)
- [Collections](009-collections.md)
- [Generators and Yield](041-generators-and-yield.md)
- [Workers and Isolates](045-workers-and-isolates.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
