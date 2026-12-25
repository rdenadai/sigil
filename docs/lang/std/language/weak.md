# `std.language.weak`: Weak References

**Status: implemented.**

An object is freed when nothing refers to it any more. Two objects that refer to each
other are never freed, and in a program that runs for months they fill the memory. A
`Weak` refers to an object and does not keep it alive:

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

fn main() -> None:
    let home = Folder('home')
    let photos = Folder('photos')
    home.add(photos)
    print(photos.path())        # home/photos
```

`home` holds `photos`, and `photos` only refers back. When `home` goes away, its folder is
freed, and `photos.parent.get()` is `None`.

Run [`11e-weak-references.sl`](../../../examples/02-intermediate/11e-weak-references.sl) for a complete program.

## `Weak[T]`

```text
fn new(target: Option[T] = None)
fn get() -> Option[T]
fn equals(other: Weak[T]) -> bool
fn hash() -> int64
```

| Form | Meaning |
|---|---|
| `Weak(value)` | refers to the object |
| `Weak[T]()` | refers to nothing, for a field that gets its object later |
| `weak.get()` | the object, or `None` when it is gone |

`T` is a class. Any other type is an error (`E0372`), and so is the type parameter of a
function or of a class of yours, which could be any type.

- **What `get` gives is an ordinary reference.** The object stays as long as the program
  holds it.
- **An object is gone** when its last ordinary reference ends. A tuple stores a
  [copy](../../02-intermediate/01-collections.md) of an object, so it does not keep the first one.
- **Two `Weak` are equal** when they refer to the same object, also after it is gone. So a
  `Weak` can be in a set, or be the key of a map. All `Weak[T]()` are equal.
- **A copy** of a `Weak` refers to the same object. In a copy of a tree, the parents are
  those of the first tree.
- A `Weak` can be in a tuple, a record, or a list. It cannot go to another worker, as its object
  cannot.

## In a lambda

A lambda in a method cannot capture `self`: the object would keep itself alive. It can
capture a `Weak`:

```sigil
fn listen(self) -> None:
    let me = Weak(self)
    self.on_change := lambda text => rename(me, text)
```

`rename` calls `get`, and does nothing when the object is gone.

## Find the cycles of a program

[`sigil lint`](../../tools/linting.md) warns when one function makes both directions
(`reference-cycle`), and [`sigil test`](../../02-intermediate/09-testing.md#objects-left-behind)
fails a test that leaves such objects behind.

[Classes](../../02-intermediate/04-classes.md) | [Standard library](../README.md)

Designed in: [SEP-092: Weak References](../../../proposals/092-weak-references.md).
