# Lengths and narrow elements that take a value computed at compile time (#889).
fn twice(n: int32) -> int32:
    return n * 2

fn square(n: int64) -> int64:
    return n * n

const SIZE = comptime square(2) + 1
const SHORT: array[int32, 5 - comptime twice(2)] = ![7]
const NARROW: array[int8, 2] = ![comptime twice(4), 1]

fn sized(x: array[int32, SIZE]) -> array[int32, comptime square(2)]:
    return ![x.get(0), x.get(1), x.get(2), x.get(3)]

fn main() -> None:
    let mixed: list[int8] = [1, comptime twice(4)]
    let single: array[int8, 1] = ![comptime twice(5)]
    print(sized(![1, 2, 3, 4, 5]))
    print(SHORT)
    print(NARROW)
    print(mixed, single)
