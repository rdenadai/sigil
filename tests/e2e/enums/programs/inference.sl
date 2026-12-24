enum Tree[T]:
    Leaf
    Node { left: Tree[T], value: T, right: Tree[T] }

enum Pack[A, B]:
    One { items: list[A], extra: Option[B] }
    Two { b: B }
    Zero

enum C:
    X
    Y { n: int32 }

record Box[T]:
    value: T
    more: list[T]

fn pick[T](a: Tree[T], b: Tree[T]) -> Tree[T]:
    return a == b ? a : b

fn opt[T](value: Option[T]) -> list[T]:
    return match value:
        None => []
        v: T => [v]

fn main() -> None:
    let n = 3
    let a = [Tree.Leaf, Tree.Node { left: Tree.Leaf, value: `x{n}`, right: Tree.Leaf }, Tree.Leaf]
    print(a)
    let b = n > 2 ? Tree.Leaf : Tree.Node { left: Tree.Leaf, value: 1.5, right: Tree.Leaf }
    print(b)
    let c = (n > 2 ? Tree.Leaf : Tree[string].Leaf, [Tree.Leaf, Tree[int32].Leaf])
    print(c)
    let d: Pack[int32, string] = Pack.One { items: [], extra: None }
    print(d)
    let e = [Pack.One { items: [], extra: `e{n}` }, Pack.One { items: [n], extra: None }, Pack.Zero]
    print(e)
    let f = Pack[int32, string].One { items: [], extra: None }
    print(f == d)
    let g = match n:
        3 => Tree.Leaf
        4 => Tree.Node { left: Tree.Leaf, value: 'g', right: Tree.Leaf }
        _ => Tree.Leaf
    print(g)
    let h = Box { value: Tree.Leaf, more: [Tree[int32].Leaf] }
    print(h)
    let i = n > 2 ? C.X : n
    print(i)
    let j = [C.X, 'text', C.Y { n: 1 }]
    print(j)
    let k = {'a': Tree.Leaf, 'b': Tree.Node { left: Tree.Leaf, value: [1], right: Tree.Leaf }}
    print(k)
    print(pick(Tree.Leaf, Tree.Node { left: Tree.Leaf, value: 2, right: Tree.Leaf }))
    print(opt(C.Y { n: 2 }))
    let l = n > 5 ? None : C.X
    print(l)
    let m = [Tree.Node { left: Tree.Leaf, value: [], right: Tree.Leaf }, Tree.Node { left: Tree.Leaf, value: ['q'], right: Tree.Leaf }]
    print(m)
    let o = [...[Tree.Leaf], Tree.Node { left: Tree.Leaf, value: `s{n}`, right: Tree.Leaf }]
    print(o)
    let p: Union[Tree[int32], string] = Tree.Leaf
    print(p)
    let q: Option[Tree[string]] = Tree.Leaf
    print(q)
    print(q ?? Tree.Leaf)
    print(Tree.Leaf == a.get(0))
    print(Tree[string].Leaf in a)
    p := 'z'
    p := Tree.Leaf
    print(p)
    q := None
    q := Tree.Leaf
    print(q)
    d := Pack.Two { b: 'b' }
    d := Pack.Zero
    print(d)
    print(un(Tree.Leaf))
    print(ret(1))
    print(R { p: Tree.Leaf })
    let us: list[Union[Tree[int32], string]] = [Tree.Leaf, 'a']
    us.append(Tree.Leaf)
    print(us)

record R:
    p: Union[Tree[int32], string]

fn un(p: Union[Tree[int32], string]) -> Union[Tree[int32], string]:
    return p

fn ret(n: int32) -> Union[Tree[int32], string]:
    return Tree.Leaf
