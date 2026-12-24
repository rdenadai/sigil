# Local functions, contracts and handlers around a match. For docs/examples/03-advanced/15h-gadts.sl.

effect Log:
    fn note(text: string) -> int32:
        ...

enum E[T]:
    N { value: int64 } -> E[int64]
    S { text: string } -> E[string]
    P { first: E[int64], second: E[string] } -> E[tuple[int64, string]]
    G { some: list[E[T]] }

fn outer[T](e: E[T], z: T) -> T:
    requires true
    ensures result == result
    fn inner[U](w: E[U], u: U) -> string:
        return match w:
            N { value } => match e:
                N { value: other } => `{value + other + u + z}`
                S { text } => `{text}{value}{u}{z}`
                _ => `{u}`
            S { text } => `{text}{u}`
            _ => '?'
    print(inner(E.N { value: 10 }, int64(20)))
    print(inner(e, z))
    return z

fn noted(value: int64) -> int64 & {Log}:
    perform Log.note('n')
    return value

fn run[T](e: E[T], z: T) -> T & {Log}:
    return match e:
        N { value } => handle noted(value):
            effect Log.note(text):
                return abort value + z
        S { text } => perform Log.note(text) > 0 ? `{text}{z}` : z
        P { first, second } => (run(first, first_of(z)), run(second, 'p'))
        G { some } => folded(some, z)

fn first_of[A, B](p: tuple[A, B]) -> A:
    let (a, _) = p
    return a

fn folded[T](some: list[E[T]], z: T) -> T & {Log}:
    let last: T = z
    for e in some:
        last := run(e, last)
    return last

fn deep(n: int32) -> E[int64]:
    let e: E[int64] = E.N { value: 1 }
    for _ in 0..n:
        e := E.G { some: [e] }
    return e

fn main() -> None:
    let n: E[int64] = E.N { value: 1 }
    let s: E[string] = E.S { text: 't' }
    print(outer(n, int64(2)))
    print(outer(s, 'z'))
    handle folded([s, s, E.G { some: [s] }], 'q'):
        effect Log.note(text):
            print(`note {text}`)
            return resume 1
    let r = handle folded([E.P { first: n, second: s }], (int64(3), 'w')):
        effect Log.note(text) => resume 1
    print(r)
    let d = handle run(deep(200), int64(4)):
        effect Log.note(text) => resume 1
    print(d)
