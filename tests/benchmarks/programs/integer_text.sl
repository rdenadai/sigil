# Integers written as text by templates: a small one, a middle one and a wide one with a sign in each line.

import std.system.env as env

fn main() -> None:
    let size = int32(env.args().get(0))
    let seed: int64 = 1
    let checksum: int64 = 0
    for i in 0..size:
        seed := (seed * 1103515245 + 12345) % 2147483648
        let wide = (seed - 1073741824) * 4294967291
        let line = `{i},{seed % 1000},{wide}`
        checksum := (checksum * 31 + len(line)) % 1000000007
    print(checksum)
