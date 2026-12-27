# The `sort` of a list, and a binary search written in Sigil.

import std.system.env as env

fn position(values: list[int64], wanted: int64) -> int64:
    let low: int64 = 0
    let high = values.len()
    loop low < high:
        let middle = low + (high - low) // 2
        if values.get(middle) < wanted:
            low := middle + 1
        else:
            high := middle
    return low

fn main() -> None:
    let size = int32(env.args().get(0))
    let values: list[int64] = []
    let seed: int64 = 1
    for i in 0..size:
        seed := (seed * 1103515245 + 12345) % 2147483648
        values.append(seed)
    values.sort()
    let checksum: int64 = 0
    for i in 0..size:
        seed := (seed * 1103515245 + 12345) % 2147483648
        checksum := (checksum * 31 + position(values, seed)) % 1000000007
    print(checksum)
