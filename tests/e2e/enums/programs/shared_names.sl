enum S:
    Rect { w: int32 }
    Dot

record Rect:
    w: int32

record Box[T]:
    w: T

enum B:
    Box { w: int32 }

enum E:
    W { n: E }
    n

fn area(v: Union[S, Rect]) -> int32:
    return match v:
        S.Rect { w } => w
        Rect { w }: Rect => w * 10
        Dot => 0

fn either(v: Union[S, Rect]) -> string:
    return match v:
        Rect => 'variant'
        Dot => 'dot'
        _: Rect => 'record'

fn boxed(v: Union[B, Box[int32]]) -> int32:
    return match v:
        B.Box { w } => w
        Box { w }: Box[int32] => w * 10

fn depth(e: E) -> int32:
    return match e:
        W { n: E.n } => 1
        W { n: inner } => 1 + depth(inner)
        n => 0

fn main() -> None:
    print(area(S.Rect { w: 1 }))
    print(area(Rect { w: 1 }))
    print(either(S.Rect { w: 1 }))
    print(either(Rect { w: 1 }))
    print(boxed(B.Box { w: 2 }))
    print(boxed(Box { w: 2 }))
    print(depth(E.W { n: E.W { n: E.n } }))
