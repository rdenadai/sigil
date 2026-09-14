# Constructors, named arguments, and cooperative C3 inheritance

class Root:
    fn describe(self) -> int32:
        return 1


class Left(Root):
    left: int32

    fn new(left: int32):
        self.left = left

    override fn describe(self) -> int32:
        return super.describe() + 10


class Right(Root):
    right: int32

    fn new(right: int32):
        self.right = right

    override fn describe(self) -> int32:
        return super.describe() + 100


class Diamond(Left, Right):
    label: string

    fn new(left: int32, right: int32, label: string = 'diamond'):
        super(right=right, left=left)
        self.label = label

    override fn describe(self) -> int32:
        return super.describe()


fn main() -> int32:
    let value: Diamond = Diamond(label='example', right=2, left=1)
    return value.describe()
