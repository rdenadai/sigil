enum Tree[T]:
    Leaf
    Node { left: Tree[T], value: T, right: Tree[T] }

enum Chain:
    End
    Link { value: int64, next: Chain }

enum Either[A, B]:
    Left { value: A }
    Right { value: B }

record Box[T]:
    tree: Tree[T]

fn insert(tree: Tree[int64], value: int64) -> Tree[int64]:
    return match tree:
        Leaf => Tree.Node { left: Tree.Leaf, value: value, right: Tree.Leaf }
        Node { left, value: v, right } if value < v => Tree.Node { left: insert(left, value), value: v, right: right }
        Node { left, value: v, right } => Tree.Node { left: left, value: v, right: insert(right, value) }

fn size[T](tree: Tree[T]) -> int64:
    return match tree:
        Leaf => 0
        Node { left, right } => 1 + size(left) + size(right)

fn single[T](value: T) -> Tree[T]:
    return Tree.Node { left: Tree.Leaf, value: value, right: Tree.Leaf }

fn swap[A, B](e: Either[A, B]) -> Either[B, A]:
    return match e:
        Left { value } => Either.Right { value: value }
        Right { value } => Either.Left { value: value }

fn build(count: int64) -> Chain:
    let chain = Chain.End
    for i in range(count):
        chain := Chain.Link { value: i, next: chain }
    return chain

fn first(chain: Chain) -> int64:
    return match chain:
        End => -1
        Link { value } => value

fn has[T](items: list[Tree[T]], item: Tree[T]) -> bool:
    return item in items

fn main() -> None:
    let t: Tree[int64] = Tree.Leaf
    for v in [5, 2, 8, 1, 9]:
        t := insert(t, v)
    print(t)
    print(size(t))
    print(size(single('a')))
    print(size(single(single(1.5))))
    print(single(single('z')))
    let trees = [Tree.Leaf, single(3), Tree.Leaf]
    print(trees)
    print(has(trees, single(3)))
    print(has(trees, single(4)))
    let e: Either[int32, string] = Either.Left { value: 3 }
    print(swap(e))
    print(swap(swap(e)) == e)
    print(Box { tree: single('b') })
    let c = build(1000000)
    print(first(c))
    let d = c
    c := Chain.End
    print(first(d))
    let m: map[Tree[int64], string] = {single(int64(1)): 'one', Tree.Leaf: 'leaf'}
    print(m.get(single(int64(1)), '?'))
    print(m.get(Tree.Leaf, '?'))
    print(m.get(single(int64(2)), '?'))
    print(size(Tree[string].Leaf))
    print(t == Tree.Leaf)
    let n = Tree[float64].Node { left: Tree.Leaf, value: 1, right: Tree.Leaf }
    print(n)
