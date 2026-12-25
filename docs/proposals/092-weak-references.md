---
sep: 092
status: proposed
proposed: 2026-12-25
approved: 
implemented: 
superseded-by:
---

# Weak References

> **Status:** proposed. Answers #615.

## Motivation

An object is freed when nothing refers to it any more. Two objects that refer to each
other are never freed: a folder that knows its children, which know their folder.
200,000 pairs of two small objects kept about 37 MB until the program ended. In a
service that runs for months this fills the memory, and there is no good way to avoid it.

## Proposal

`Weak[T]` refers to an object and does not keep it alive.

```sigil
from std.weak import Weak

class Folder:
    pub name: string
    pub parent: Weak[Folder] = Weak[Folder]()
    pub children: list[Folder] = []

    fn new(name: string):
        self.name = name

    pub fn add(self, child: Folder) -> None:
        child.parent := Weak(self)
        self.children.append(child)

    pub fn path(self) -> string:
        return match self.parent.get():
            parent: Folder => `{parent.path()}/{self.name}`
            None => self.name

fn main():
    let home = Folder('home')
    let photos = Folder('photos')
    home.add(photos)
    print(photos.path())        # home/photos
```

When `home` goes away, the folder is freed, and `photos.parent.get()` is `None`.

| Form | Meaning |
|---|---|
| `Weak(object)` | refers to the object |
| `Weak[T]()` | refers to nothing, for a field that gets its object later |
| `weak.get() -> Option[T]` | the object, or `None` when it is gone |

There is nothing more. `weak.get() is None` tells whether the object is gone.

### Rules

- **`T` is a class**, also a generic one such as `Weak[Tree[int32]]`, or a class of
  `std.collections`. Other types are an error of the compiler. Records, tuples and
  numbers are values without an identity. A list or a map can be a field of a class.
- **`get` keeps the object alive** for as long as the program holds what it got, so an
  object cannot disappear while it is in use.
- **An object is gone** at the moment when its last ordinary reference ends, before its
  fields are freed. Nothing that runs during that can get it back.
- **Equality and hash** are those of the identity: two `Weak` are equal when they were
  made from the same object, also after it is gone. So a `Weak` can be in a set or be
  the key of a map. All `Weak[T]()` are equal.
- **Text**: `print(weak)` prints `Weak`, like every class without a `to_string`. It does
  not print the object, which could lead back to itself.
- **Copies**: `clone`, and the frozen copy that a tuple or a record stores, give a `Weak`
  to the same object. So in a copy of a whole tree, the parents are still those of the
  first tree. The class can write its own `clone` that connects them again.
- **Frozen values**: a frozen object with a `Weak` stays frozen, and what `get` gives is
  as it was. The `Weak` does not freeze its object.
- **Workers**: a `Weak` cannot be sent to another worker (`E0329`), like the class it
  refers to.

### Functions that hold their owner

A function that an object stores, and that uses the object, is a cycle too:

```sigil
let me = Weak(self)
self.on_change = lambda text => rename(me, text)     # holds no reference to self
```

## Implementation

- An object already has a count of references, with one bit that marks it as frozen. A
  second bit marks an object that a `Weak` refers to. Only when the count reaches zero
  does the runtime look at it, so a program without `Weak` has one test for each freed
  object, and its objects stay as large as they are.
- A `Weak` holds a small counted cell with the address of its object. A table of the
  runtime leads from an object with the bit to its cell, so that there is one cell for
  each object, which gives equality and hash.
- When the count reaches zero, the runtime clears the address in the cell first, and then
  frees the object, or puts it in the queue of objects to free. `get` sees the address or
  nothing.
- Each worker has its own table. No lock and no atomic operation is needed.

### Tests

With AddressSanitizer and its check for leaks: a tree with parents is freed; `get` after
the end, during the freeing of a chain, and from a field of a freed object; a new object
at the address of an old one; `Weak` in sets and as keys; copies and frozen values; a
`Weak` that outlives its object, and one that does not; workers, and effects that suspend.
A measurement shows that programs without `Weak` do not get slower.

## Alternatives

- **A collector for cycles.** It would free them without any work of the programmer.
  Rejected for now: it needs pauses, and knowledge of every reference that native code
  holds. `Weak` covers the usual cases, and a collector stays possible.
- **`weak` as a word before a field**, as in Swift. It reads well, but it is new syntax,
  and every read of the field gives an `Option` that its type does not show.
- **A reference that ends the program when the object is gone** (`unowned` in Swift).
  Rejected: one kind is enough, and it does not end the program.
- **`Option[Weak[T]]` in place of `Weak[T]()`.** It works too, but then a program has two
  kinds of nothing to look at.
- **`Weak` of a protocol.** A value of a protocol can be a record, which has no identity.
  It can come later for protocols that only classes have.
- **A copy that connects the parents again.** It would be what one wants for a tree, but a
  copy of one child would still have to refer to the old parent, so the result would
  depend on where the copy starts.

## See Also

- [Workers and Isolates](045-workers-and-isolates.md), for what can be sent
- [Core Protocols](058-core-protocols.md), for `clone`, equality and text
- [SEP index](README.md)
