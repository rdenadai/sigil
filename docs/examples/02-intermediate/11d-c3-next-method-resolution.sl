# C3 next-method resolution when an intermediate base skips the override

class Root:
    fn value() -> int32:
        return 1


# `Left` does NOT override `value`, so `super.value()` jumps past it to `Right`.
class Left(Root):
    fn marker() -> int32:
        return 0


class Right(Root):
    override fn value() -> int32:
        return super.value() + 10


class Child(Left, Right):
    override fn value() -> int32:
        return super.value()


fn main() -> int32:
    let child: Child = Child()
    return child.value() + 1
