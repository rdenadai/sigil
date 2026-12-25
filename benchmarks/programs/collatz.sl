# Checked integer arithmetic and branches: the length of the Collatz sequence of each number up to the size.

import std.system.env as env

fn main() -> None:
    let size = int64(env.args().get(0))
    let total: int64 = 0
    let longest: int64 = 0
    let start: int64 = 1
    loop start <= size:
        let n = start
        let steps: int64 = 0
        loop n != 1:
            if n % 2 == 0:
                n := n // 2
            else:
                n := 3 * n + 1
            steps += 1
        total += steps
        if steps > longest:
            longest := steps
        start += 1
    print(`{total} {longest}`)
