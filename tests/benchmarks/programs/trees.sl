# Objects that hold each other: complete binary trees are made, walked and dropped, while one of them stays alive.

import std.system.env as env

class Node:
    pub left: Option[Node]
    pub right: Option[Node]
    pub value: int64

    fn new(left: Option[Node], right: Option[Node], value: int64):
        self.left = left
        self.right = right
        self.value = value

fn grown(depth: int32, value: int64) -> Node:
    if depth == 0:
        return Node(None, None, value)
    return Node(grown(depth - 1, 2 * value), grown(depth - 1, 2 * value + 1), value)

fn total(tree: Option[Node]) -> int64:
    return match tree:
        None => 0
        node: Node => node.value + total(node.left) + total(node.right)

fn main() -> None:
    let rounds = int32(env.args().get(0))
    let kept = grown(14, 1)
    let checksum: int64 = 0
    for round in 0..rounds:
        checksum := (checksum * 31 + total(grown(10, int64(round)))) % 1000000007
    print(`{checksum} {total(kept)}`)
