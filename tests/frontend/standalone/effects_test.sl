effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn two_choices() -> int32 & {Choice}:
    let first = perform Choice.pick(1)
    let second = perform Choice.pick(2)
    return first + second

test 'ternary arms can resume directly at the end of a handler':
    let total = handle two_choices():
        effect Choice.pick(value):
            return value == 1 ? (resume 7) : resume 9
    assert_eq(total, 16)

test 'a guarded match arm can resume with its bound value':
    let total = handle two_choices():
        effect Choice.pick(value):
            return match (value, value * 10):
                (1, selected) if selected > 0 => resume selected
                (_, selected) => resume selected + 1
    assert_eq(total, 31)

class Root:
    root: int32 = 0
    fn new(amount: int32 = 1):
        self.root := amount

class Left(Root):
    value: int32 = 0
    fn new() & {Choice}:
        super(amount=4)
        self.value := perform Choice.pick(1)

class Right(Root):
    other: int32 = 0
    fn new(amount: int32 = 3):
        self.other := amount

class Both(Left, Right):
    fn new() & {Choice}:
        let unused: int32 = 0

test 'only the first matching constructor in C3 order takes a super argument':
    let result: Both = handle Both():
        effect Choice.pick(value) => resume 7
    assert_eq(result.other, 4)
    assert_eq(result.value, 7)
    assert_eq(result.root, 1)
