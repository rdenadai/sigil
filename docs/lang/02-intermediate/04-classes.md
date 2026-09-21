# Classes and Inheritance

**Status: implemented.** See [SEP-012](../../proposals/012-classes.md).

Classes group fields and methods. Methods receive `self`; constructors are
declared with `new`. Classes can inherit from multiple bases using C3 method
resolution, and `super` delegates to the next implementation.

```sigil
class Counter:
    value: int32

    fn new(value: int32):
        self.value = value

    fn current(self) -> int32:
        return self.value

fn main() -> int32:
    let counter = Counter(40)
    return counter.current() + 2
```

Abstract classes, generic classes, managed fields, and implicit `self` have
passing corpus programs. See [`11b-abstract-classes.sl`](../../examples/02-intermediate/11b-abstract-classes.sl),
[`11c-generic-abstract-classes.sl`](../../examples/02-intermediate/11c-generic-abstract-classes.sl),
and [`11d-c3-next-method-resolution.sl`](../../examples/02-intermediate/11d-c3-next-method-resolution.sl).
The original [`11-classes.sl`](../../examples/02-intermediate/11-classes.sl)
remains a code-generation xfail because it includes an unsupported void method.

Keep construction and member access as separate expressions. Constructors are
ordinary calls, while methods are selected from a named value. `self` is
explicit in ordinary methods; supported inheritance forms are shown in the
later corpus examples.

[Previous: Pipes](03-pipes.md) | [Intermediate](README.md) | Next: [Modules](05-modules.md)
