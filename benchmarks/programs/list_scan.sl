# The work of `array_scan.sl` with a list, whose length can change.

import std.system.env as env

const LENGTH = 4096

fn main() -> None:
    let rounds = int32(env.args().get(0))
    let values: list[int64] = []
    let seed: int64 = 1
    for i in 0..LENGTH:
        seed := (seed * 1103515245 + 12345) % 2147483648
        values.append(seed % 1000)
    let checksum: int64 = 0
    for round in 0..rounds:
        let sum: int64 = 0
        for i in 0..LENGTH:
            sum += values.get(i)
        let small: int64 = 0
        for i in 0..LENGTH:
            if values.get(i) < 500:
                small += 1
        let running: int64 = 0
        for i in 0..LENGTH:
            running += values.get(i)
            values.set(i, running % 1000)
        checksum := (checksum * 31 + sum + small) % 1000000007
    print(checksum)
