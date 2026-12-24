# Alternatives, guards, lambdas and refinements under equalities. For docs/examples/03-advanced/15h-gadts.sl.

type Small = int64 where 0 <= value <= 9

enum E[T]:
    N { value: int64 } -> E[int64]
    L { items: list[T] } -> E[list[T]]
    S { items: set[T] } -> E[set[T]]
    A { n: int32 }
    Q { head: E[T] } -> E[list[T]]
    P { pair: tuple[T, T] } -> E[tuple[T, T]]

fn label[T](e: E[T]) -> string:
    return match e:
        L { items: [] } or S or N { value: 0 } => 'empty or set'
        N { value: n } or Q { head: N { value: n } } if n > 2 => `big {n}`
        A or N { value: _ } if false => 'never'
        L or N => 'other'
        _ => 'rest'

fn count[T](e: E[T], f: Callable[T, int64], x: T) -> int64:
    return match e:
        L { items: values } => f([...values, ...x])
        S { items: values } => f(values) + f(x)
        N { value } => f(value)
        _ => f(x)

fn main() -> None:
    let empty: E[list[int32]] = E.L { items: [] }
    print(label(empty))
    print(label(E.S { items: {1} }))
    print(label(E.N { value: 0 }))
    print(label(E.N { value: 7 }))
    print(label(E.Q { head: E.N { value: 8 } }))
    print(label(E.Q { head: E.N { value: 1 } }))
    print(label(E.L { items: ['x'] }))
    let other: E[string] = E.A { n: 1 }
    print(label(other))
    print(count(E.L { items: [1, 2] }, lambda v => len(v), [3]))
    print(count(E.S { items: {1, 2} }, lambda v => len(v), {3}))
    let small: E[Small] = E.A { n: 1 }
    print(count(small, lambda v => int64(v), Small(3)))
    let listed: E[list[Small]] = E.L { items: [Small(3)] }
    let more: list[Small] = [3]
    print(count(listed, lambda v => len(v), more))
    print(listed)
    let pair: E[tuple[Small, Small]] = E.P { pair: (Small(1), Small(2)) }
    print(`{pair} {label(pair)}`)
