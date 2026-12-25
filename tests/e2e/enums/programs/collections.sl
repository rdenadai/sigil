from std.data.collections import PersistentVector

enum Shape:
    Circle { radius: int32 }
    Named { name: string }
    Empty

fn big(s: Shape) -> bool:
    return match s:
        Circle { radius } => radius > 2
        _ => false

fn rank(s: Shape) -> int32:
    return match s:
        Circle { radius } => radius
        Named { name } => 100
        Empty => 0

fn swap(t: tuple[Shape, Shape]) -> tuple[Shape, Shape]:
    let (a, b) = t
    return (b, a)

fn cat(items: list[Shape]) -> int32:
    let n = 0
    for i in items:
        n := n + rank(i)
    return n

fn classify(t: tuple[Shape, Shape]) -> string:
    return match t:
        (Empty, Empty) => 'both empty'
        (Circle { radius: 1..5 }, _) => 'small circle first'
        (_, Named { name: 'x' or 'y' } as n) => `{n} last`
        _ => 'other'

fn first(items: list[Shape]) -> string:
    return match items:
        [] => 'none'
        [Empty] => 'only empty'
        [Circle { radius }, ...rest] => `circle {radius} then {rest.len()}`
        _ => 'more'

fn opt(o: Option[Option[Shape]]) -> string:
    return `{o}`

fn main() -> Result[None, PipelineError]:
    let xs = [Shape.Circle { radius: 3 }, Shape.Empty, Shape.Named { name: `n{1}` }, Shape.Circle { radius: 1 }]
    print(xs.contains(Shape.Empty))
    xs.remove(1)
    print(xs)
    print(xs.pop())
    xs.insert(0, Shape.Empty)
    xs.set(1, Shape.Empty)
    xs.reverse()
    print(xs)
    print(try to_list(xs |> filter(big)))
    print(try to_list(xs |> transform(rank)))
    print(swap((Shape.Empty, Shape.Named { name: `z{3}` })))
    print(cat([Shape.Empty, Shape.Circle { radius: 4 }]))
    print(classify((Shape.Empty, Shape.Empty)))
    print(classify((Shape.Circle { radius: 3 }, Shape.Empty)))
    print(classify((Shape.Empty, Shape.Named { name: 'x' })))
    print(first([]))
    print(first([Shape.Empty]))
    print(first([Shape.Circle { radius: 8 }, Shape.Empty]))
    print(opt(Shape.Named { name: `o{1}` }))
    print(xs == xs)
    let v = PersistentVector[Shape]([Shape.Empty, Shape.Named { name: `v{1}` }])
    print(v.append(Shape.Circle { radius: 1 }))
    let m = {Shape.Named { name: `k{1}` }: [Shape.Empty]}
    for k in m.keys():
        print(k)
    for val in m.values():
        print(val)
    let ix = {Shape.Empty: Shape.Named { name: `iv{1}` }}
    for val in ix.values():
        print(val)
    print(Shape.Named { name: `k{1}` } in m)
    let s = {Shape.Named { name: `k{1}` }, Shape.Empty}
    s.add(Shape.Named { name: `k{1}` })
    s.remove(Shape.Empty)
    print(s)
    print(m.contains([Shape.Empty], by=MapPart.Value))
    let z = Shape.Named { name: `cap{1}` }
    let f = lambda => z
    let arr = ![z, Shape.Empty]
    print(arr)
    let e: Shape = xs.len() > 100 ? Shape.Empty : z
    print(e)
    let oo: Option[Shape] = None
    print(oo ?? z)
    print(oo ?? Shape.Empty)
    return Ok(None)
