from std.language.weak import Weak

class Node:
    pub n: int32
    pub next: Option[Node] = None
    pub back: Weak[Node] = Weak[Node]()

    fn new(n: int32):
        self.n = n

fn state(weak: Weak[Node]) -> string:
    return match weak.get():
        node: Node => `{node.n}`
        None => 'gone'

effect Choice:
    fn pick() -> int32:
        ...

fn work(node: Node) -> int32 & {Choice}:
    let weak = Weak(node)
    let own = Weak(Node(9))
    let picked: int32 = perform Choice.pick()
    assert_eq(state(weak), '3')
    assert_eq(state(own), 'gone')
    return picked

test 'weak references remain non-owning inside two independent resumptions':
    let node = Node(3)
    let total = handle work(node):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    assert_eq(total, 3)
    assert_eq(state(Weak(node)), '3')
