# Local functions: captures, recursion, and generic local calls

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

    let operation: Callable[int32, int32] = identity[int32]
    return add(2) + sum_to(4) + operation(1) - 10
