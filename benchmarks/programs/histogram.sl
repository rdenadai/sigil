# Reads and writes of a map: how often each key occurs, with few and with many keys.

import std.system.env as env

fn count(size: int32, keys: int64) -> int64:
    let counts: map[int64, int64] = {}
    let seed: int64 = 1
    for i in 0..size:
        seed := (seed * 1103515245 + 12345) % 2147483648
        let key = seed // 8 % keys
        counts.set(key, counts.get(key, 0) + 1)
    let checksum: int64 = 0
    for key in counts.keys():
        checksum := (checksum * 31 + key * counts.get(key, 0)) % 1000000007
    return checksum

fn main() -> None:
    let size = int32(env.args().get(0))
    print(`{count(size, 100)} {count(size, 50000)}`)
