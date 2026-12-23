# Local functions: captures, recursion, and generic local calls

protocol Named:
    fn name(self) -> string:
        ...

class Sensor:
    pub fn name(self) -> string:
        return 'roof'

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

    let operation: Callable[int32, int32] = identity[int32]
    return add(2) + sum_to(4) + operation(1) - 10
