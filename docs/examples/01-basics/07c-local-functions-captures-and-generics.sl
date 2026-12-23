# Local functions: captures, recursion, and generic local calls

protocol Named:
    fn name(self) -> string:
        ...

class Sensor:
    pub fn name(self) -> string:
        return 'roof'

class Counter:
    pub value: int32 = 0

# `again` captures `label`, uses `T` of the function around it, and calls itself.
fn repeat[T](value: T, label: string) -> list[T]:
    fn again[U](extra: U, n: int32) -> list[T]:
        if n == 0:
            return [value]
        print(`{label} {n}`)
        print(extra)
        return again(extra, n - 1)
    return again('extra', 2)

fn main() -> int32:
    # `add` captures `base` from the enclosing scope.
    let base: int32 = 10
    fn add(value: int32) -> int32:
        return value + base

    # Recursive local function.
    fn sum_to(n: int32) -> int32:
        if n == 0:
            return 0
        return n + sum_to(n - 1)

    # Generic local function specialized as `Callable[int32, int32]`.
    fn identity[T](value: T) -> T:
        return value

    # A bound works as in a top-level function.
    fn label[T: Named](value: T) -> string:
        return `<{value.name()}>`
    print(label(Sensor()))
    print(repeat(5, 'left'))

    # A closure can assign a field of a captured object. The default reads the `step` of `main`.
    let counter = Counter()
    let step = 5
    fn advance(by: int32 = step) -> None:
        counter.value += by
    fn twice(step: int32) -> None:
        advance()
        advance(step)
    twice(1)
    print(counter.value)

    let operation: Callable[int32, int32] = identity[int32]
    return add(2) + sum_to(4) + operation(1) - 10
