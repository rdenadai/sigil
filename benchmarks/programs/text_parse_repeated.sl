# Parse the same fields again on each iteration.

import std.system.env as env

fn main() -> None:
    let size = int32(env.args().get(0))
    let line = ' 37 , 91 '
    let checksum: int64 = 0
    for i in 0..size:
        let fields = line.split(',')
        let value = int64(fields.get(0).trim()) + int64(fields.get(1).trim())
        checksum := (checksum * 31 + value + int64(i)) % 1000000007
    print(checksum)
