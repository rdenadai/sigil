enum P:
    A
    B { x: int32 }

record Q:
    x: int32

enum W[T]:
    N
    V { v: T }

record D:
    w: W[P] = W[P].N

class C:
    w: W[W[P]] = W[W[P]].N

    fn show(self) -> string:
        return W[P].N.to_string()

fn number(w: W[Q]) -> int32:
    return match w:
        N => 1
        V { v } => v.x

fn empty[T](value: T) -> W[T]:
    return value == value ? W[T].N : W.V { v: value }

async fn later() -> W[Q]:
    return W[Q].N

async fn main() -> None:
    print(W[P].N)
    print(number(W[Q].N))
    print(number(W[Q].V { v: Q { x: 7 } }))
    print([W[P].N, W.V { v: P.B { x: 2 } }])
    print(W[Option[Q]].N)
    print(W[W[W[P]]].N)
    print(D {})
    let c = C()
    print(c.w)
    print(c.show())
    print(empty('a'))
    print(await later())
    print(W[P].N == W.V { v: P.A })
