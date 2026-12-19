---
sep: 053
status: proposed
proposed: 2026-12-19
approved:
implemented:
superseded-by:
---

# Persistent Collections

> **Status:** proposed. Design only; nothing is implemented. All APIs on
> this page are proposed. Extends [SEP-042](042-standard-library-modules.md)
> with a new module, `std.collections`.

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
| `PersistentMap[K, V]` | hash array mapped trie (HAMT) | `get`, `put`, `remove`: O(log32 n) expected |
| `PersistentSet[T]` | HAMT with unit values | `contains`, `add`, `remove`: O(log32 n) expected |
| `PersistentList[T]` | singly linked cons list | `prepend`, `head`, `tail`: O(1) |

Keys of `PersistentMap` and elements of `PersistentSet` must be hashable,
with the rules of `map` and `set` (SEP-009).

### API sketch

Each type offers the reading methods of its mutable counterpart and returns
new versions from every update:

```text
PersistentVector[T]
  new(items: list[T])         len() -> int64        get(i) -> T
  set(i, x) -> PersistentVector[T]                  append(x) -> PersistentVector[T]
  pop() -> PersistentVector[T]                      to_list() -> list[T]
  iter() -> Iterator[T]

PersistentMap[K, V]
  new(items: map[K, V])       len()                 get(k) -> Option[V]
  put(k, v) -> PersistentMap[K, V]                  remove(k) -> PersistentMap[K, V]
  contains(k) -> bool         to_map() -> map[K, V] iter() -> Iterator[tuple[K, V]]

PersistentSet[T]              PersistentList[T]
  add, remove, contains,        prepend(x), head() -> Option[T],
  union, to_set, iter           tail() -> Option[PersistentList[T]], iter
```

An invalid index traps, as for lists. Every method is pure (SEP-046): it
reads its receiver and returns a new value.

`iter()` is a generator ([SEP-041](041-generators-and-yield.md)), so the
types work with `for`, `transform`, and `|>` like other iterable values.
Because a version never changes, iteration never reports `source_mutated`.

### Structural sharing and ownership

Nodes are immutable once published. An update copies the path from the root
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

### Equality and printing

Classes compare by identity in Sigil ([SEP-017](017-protocols.md)), and
Sigil has no operator overloading for user types. If these types are written
as classes, `a == b` compares identity. The API therefore provides
`equals(other) -> bool` (structural, element `==`), `hash() -> int64`, and
`to_string()`. Whether the compiler should give them structural `==` and
hashing, so they can be map keys and set elements, is an open question.

### What is Sigil and what is native

Following SEP-042's rule "prefer Sigil code", the algorithms are written in
`src/std/collections.sl` as generic classes ([SEP-021](021-generics.md)):
trie descent, path copying, HAMT bitmap indexing, and the cons list. Each
node holds its children in a frozen list.

They need three natives:

| Native | Lowering | Why |
|---|---|---|
| `popcount(bits: int32) -> int32` | `llvm.ctpop.i32` | HAMT child index from a bitmap |
| `hash_of[T](value: T) -> int64` | runtime type-ops hash | HAMT needs the hash that `map` and `set` already use |
| `values_equal[T](a: T, b: T) -> bool` | runtime type-ops equality | key comparison inside a generic body without a protocol bound |

`hash_of` and `values_equal` take type parameters. SEP-042 forbids that for
natives; SEP-045 made an exception for `std.worker`, whose lowering receives
the type-ops descriptor of each type argument. This SEP asks for the same
exception for these two natives.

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
- [SEP-046](046-pure-functions.md): pure methods. Optional; the module works
  without `pure`, which only documents and checks it.

Optional: [SEP-055](055-static-verification.md); see above.

## Phasing

1. **MVP:** `PersistentVector` and `PersistentList` in Sigil, `popcount`,
   `equals`, `to_list`, `iter`. Benchmarks against `list` copies.
2. `PersistentMap` and `PersistentSet` with `hash_of` and `values_equal`.
3. Transient batch building (`PersistentVector.build(...)` with in-place
   updates before publish), if benchmarks need it.
4. Structural `==` and hashing, if accepted.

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

## Open questions

- Compiler-owned structural `==`, hashing, and `print` for these types, or
  methods only?
- Literal support (`PersistentVector[int32]([1, 2])` is verbose); a
  `persistent` conversion from `list`?
- Are frozen lists the right child storage, or should nodes be a fixed-size
  array type?
- Should `PersistentList` exist, given that `PersistentVector` covers most
  uses?

## Status

Proposed. `std.collections` does not exist.

## See also

- [Standard Library Modules](042-standard-library-modules.md)
- [Collections](009-collections.md)
- [Generators and Yield](041-generators-and-yield.md)
- [Workers and Isolates](045-workers-and-isolates.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
