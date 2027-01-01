---
sep: 092
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [memory]
depends-on: [012]
related: [025, 036]
---

# Weak References

> **Status:** implemented. Answers #615.

**Guide:** [`std.language.weak`](../lang/std/language/weak.md). **Example:** [`11e-weak-references.sl`](../examples/02-intermediate/11e-weak-references.sl).

## Motivation

An object is freed when nothing refers to it any more. Two objects that refer to each
other are never freed: a folder that knows its children, which know their folder.
200,000 pairs of two small objects kept about 37 MB until the program ended. In a
service that runs for months this fills the memory, and there is no good way to avoid it.

## Proposal

`Weak[T]` refers to an object and does not keep it alive.

```sigil
from std.language.weak import Weak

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
| `Weak(value)` | refers to the object |
| `Weak[T]()` | refers to nothing, for a field that gets its object later |
| `weak.get() -> Option[T]` | the object, or `None` when it is gone |

There is nothing more. `weak.get() is None` tells whether the object is gone.

### Rules

- **`T` is a class**, also a generic one such as `Weak[Tree[int32]]`, or a class of
  `std.data.collections`. Other types are an error of the compiler (`E0372`). Records, tuples and
  numbers are values without an identity. A list or a map can be a field of a class. The type
  parameter of another declaration is an error too, because it can be any type.
- **`get` keeps the object alive** for as long as the program holds what it got, so an
  object cannot disappear while it is in use.
- **An object is gone** at the moment when its last ordinary reference ends, before its
  fields are freed. Nothing that runs during that can get it back.
- **Equality and hash** are those of the identity: two `Weak` are equal when they were
  made from the same object, also after it is gone. So a `Weak` can be in a set or be
  the key of a map. All `Weak[T]()` are equal. The identity is that of `==` for objects, so
  a `Weak` to a frozen copy of an object is equal to one to the object.
- **Text**: `print(weak)` prints `Weak`, like every class without a `to_string`. It does
  not print the object, which could lead back to itself.
- **Copies**: a `Weak` never changes, so `clone`, a tuple and a record share it, and a field of
  a record can have the type `Weak[T]`, although it cannot have the type `T`. So in a copy of
  a whole tree, the parents are still those of the first tree. The class can write its own
  `clone` that connects them again. A tuple stores a frozen copy of an object, which is another
  object: a `Weak` to the first one does not see it.
- **Frozen values**: a frozen object with a `Weak` stays frozen, and what `get` gives is
  as it was. The `Weak` does not freeze its object.
- **Workers**: a `Weak` cannot be sent to another worker (`E0329`), like the class it
  refers to.

### Finding cycles

The compiler cannot know in general whether a program makes a cycle: `children: list[Folder]`
can hold a tree, which is fine, or a folder that contains itself. An error for every type that
leads back to itself would refuse each tree and each linked list. So there are three levels:

| What | When | Result |
|---|---|---|
| A lambda in a method captures `self` | always a cycle when the object keeps it | the error `E0381`, which exists ([SEP-007](007-functions.md)) |
| One function makes both directions | almost always a cycle | the lint rule `reference-cycle` (`L0502`) |
| Anything else | only the running program knows | `sigil test` reports objects that are left |

**The lint rule** looks at the writes in one function: a field of `a` gets `b`, or a collection
in a field of `a` gets it, and a field of `b` gets `a`. It warns at the second write:

```text
warning[L0502]: `child` and `self` refer to each other, so neither is ever freed
  --> folder.sl:10:9
   |
10 |         child.parent := self
   |         ^^^^^^^^^^^^
   = help: Give `parent` the type `Weak[Folder]`, and write `child.parent := Weak(self)`
```

`a` and `b` are variables or `self`, and a collection is a `list`, a `set` or a `map`. An object
that gets itself is a cycle too. The rule says nothing about a cycle that is made in several
functions, or by writes in different branches. It says nothing either when a variable got another
object between the writes, or when the function gives the field another value later. As for every rule
([SEP-036](036-linter.md)), a project can set it to `deny`, and then `sigil lint` fails, or allow it
at one line.

**The test report**: when a test ends, `sigil test` counts the objects that nothing in the
program can reach any more and that are still there. It names their classes and how many, and
the test fails:

```text
2 objects are left that nothing can reach: 2 Folder
help: objects that refer to each other are never freed; use `Weak` of std.language.weak for one direction, or call `allow_cycles()` of std.language.testing
```

The count includes what only such objects refer to, but no `Weak`, which keeps nothing alive. A test that wants them calls `allow_cycles()` of
`std.language.testing`. In a test with parameters each case is checked on its own, so the runner looks for the
smallest case that leaves objects. A test that fails for another reason shows only that. A normal
program does not count, and pays nothing.

What a module variable or a Task reaches is in use, and the objects of other workers are
not counted. The report is about objects of classes: a function that holds a list with itself is not
found, and what a paused generator, a Task, or the state of an effect holds counts as in use.

The search may take five seconds. When it takes longer or fails, the test passes, and `sigil test` says
so under its name, because silence would look like a test without cycles:

```text
test friends ... ok
note: the search for objects that nothing can reach gave up: it took more than 5 seconds
```

### Functions that hold their owner

A lambda cannot capture `self` (`E0381`). A `Weak` is the way to use the object in one, so a
`Weak` can be captured, although its type names the class:

```sigil
let me = Weak(self)
self.on_change = lambda text => rename(me, text)     # does not keep self alive
```

## Implementation

- An object already has a count of references, with one bit that marks it as frozen. A
  second bit marks an object that a `Weak` refers to. Only when the count reaches zero
  does the runtime look at it, so a program without `Weak` has one test for each freed
  object, and its objects stay as large as they are.
- A `Weak` is a class of `src/std/language/weak.sl` that holds a small counted cell (`src/runtime/weak.c`)
  with the address of its object and its number, which gives equality and hash. A table of the
  runtime leads from an object with the bit to its cell, so that there is one cell for each
  object. The end of the last `Weak` removes the cell and the bit.
- An object with the bit is never taken for one that a single reference holds, so nothing changes
  or freezes it in place while a `Weak` can still see it.
- When the count reaches zero, the runtime clears the address in the cell first, and then
  frees the object, or puts it in the queue of objects to free. `get` sees the address or
  nothing.
- Each worker has its own table. No lock and no atomic operation is needed.
- For the report of `sigil test`, the runtime keeps a table of the living objects in a build
  for tests only (`src/runtime/testing/objects.c`). The code of each class says how to release the
  fields of an object, and so which objects it refers to. The search releases the fields of every
  living object and counts what each gets back. One that gets back less than its count has an owner
  outside, and it and all it leads to are in use. This destroys the objects, so a forked process
  does it. That process cannot act outside of its own memory: it has `/dev/null` in the place of every
  open file, it never releases a file, a child process, a socket, a database, shared memory, a
  worker or a Task, and it runs no code of the program. On Windows there is no report.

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

## Revision history

### Update — 2026-12-28

- Classified weak references under memory management and linked classes, linear values
  and linting.
