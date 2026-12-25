# Flat storage: the distance of every node from the first one, in a random graph with four edges for each node.

import std.system.env as env

fn main() -> None:
    let size = int32(env.args().get(0))
    let edges: list[int32] = []
    let seed: int64 = 1
    for node in 0..size:
        for edge in 0..4:
            seed := (seed * 1103515245 + 12345) % 2147483648
            edges.append(int32(seed // 8 % int64(size)))
    let distances: list[int32] = []
    for node in 0..size:
        distances.append(-1)
    distances.set(0, 0)
    let queue: list[int32] = [0]
    let head: int64 = 0
    loop head < queue.len():
        let node = queue.get(head)
        head += 1
        let edge_start = int64(node) * 4
        for offset in 0..4:
            let next = edges.get(edge_start + int64(offset))
            if distances.get(next) < 0:
                distances.set(next, distances.get(node) + 1)
                queue.append(next)
    let checksum: int64 = 0
    for distance in distances:
        checksum := (checksum * 31 + int64(distance + 1)) % 1000000007
    print(`{queue.len()} {checksum}`)
