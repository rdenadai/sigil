import std.system.env as env
from std.data.collections import PriorityQueue

fn main() -> None:
    let n = int64(env.args().get(0))
    let shape = env.args().get(1)
    let drain = int64(env.args().get(2))
    let seed = int64(env.args().get(3))
    let values: list[int64] = []
    for i in 0..n:
        seed := (seed * 1103515245 + 12345) % 2147483648
        let v = shape == 'reverse' ? n - i : (shape == 'sorted' ? i : seed % 10000000)
        values.append(v)
    let q = PriorityQueue[int64](values)
    print(q.len())
    print(q.first())
    let checksum: int64 = 0
    for i in 0..drain:
        let v = q.pop() ?? -1
        checksum := (checksum * 31 + v) % 1000000007
    print(checksum)
    print(q.len())
