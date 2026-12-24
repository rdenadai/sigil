# Equalities between parameters, and patterns inside patterns. For docs/examples/03-advanced/15h-gadts.sl.

enum E[T]:
    N { value: int64 } -> E[int64]
    L { items: list[T] } -> E[list[T]]
    U { left: T } -> E[tuple[T, T]]
    O { v: T }

pure fn size[T](e: E[T], n: int64) -> int64:
    requires n > 0
    ensures result > 0
    return match e:
        N => n
        L => 1
        _ => n

pure fn deep[T](e: E[T]) -> string:
    return match e:
        L { items: [] } => 'none'
        L { items: [x, ..._] } => deep(E.O { v: x })
        L => 'more'
        U { left } => deep(E.O { v: left })
        N { value } => `{value}`
        O { v } => `{v}`

pure fn know[T](e: E[T], inner: E[T], y: T) -> T:
    return match (e, inner):
        (L { items: a }, O { v: [x, ...rest] }) => [x, ...a, ...rest]
        (O { v }, N { value }) => v + value + 1
        (N { value }, _) => value
        _ => y

enum Same[A, B]:
    Refl -> Same[A, A]

fn go[T](proof: Same[T, list[int64]], x: T) -> int64:
    return match proof:
        Refl => len(x)

fn nested[T](e: E[list[T]], y: T) -> T:
    return match e:
        L { items: [x, ..._] } => x
        O { v: [x, ..._] } => x
        _ => y

fn refine[T, U](a: Same[T, list[U]], b: E[U], x: T) -> T:
    return match (a, b):
        (Refl, N { value }) => [value, ...x]
        _ => x

fn main() -> None:
    print(size(E.L { items: [1] }, 3))
    print(deep(E.L { items: [[1], [2]] }))
    print(deep(E.L { items: [E.N { value: 1 }] }))
    print(deep(E.U { left: 'q' }))
    print(know(E.L { items: ['a'] }, E.O { v: ['b', 'c'] }, []))
    print(know(E.O { v: int64(1) }, E.N { value: 5 }, int64(0)))
    print(go(Same.Refl, [int64(1), 2]))
    print(nested(E.L { items: [3] }, 4))
    print(refine(Same.Refl, E.N { value: 1 }, [int64(5)]))
