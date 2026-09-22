# Functions and lambdas

# `fn` and `function` are equivalent keywords.
fn add(x: int32, y: int32) -> int32:
    return x + y

function mul(x: int32, y: int32) -> int32:
    return x * y

fn increment(x: int32) -> int32:
    return x + 1

fn apply(operation: Callable[int32, int32]) -> int32:
    return operation(41)

fn make_adder(offset: int32) -> Callable[int32, int32]:
    let operation: Callable[int32, int32] = lambda value: int32 -> int32 => value + offset
    return operation

fn main() -> int32:
    let named_result: int32 = apply(increment)
    let offset: int32 = 1
    let captured: Callable[int32, int32] = lambda value: int32 -> int32 => value + offset
    let captured_result: int32 = apply(captured)
    let returned: Callable[int32, int32] = make_adder(1)
    let result: int = named_result + captured_result + returned(41) - 84
    print(result)
    return result
