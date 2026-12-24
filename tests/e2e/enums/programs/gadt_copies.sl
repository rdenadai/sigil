# Order, clones, comptime values and long literals of enums with result types. For docs/examples/03-advanced/15h-gadts.sl.

@derive(Comparable)
enum E[T]:
    N { value: int64 } -> E[int64]
    F { value: float32, text: string }
    W { inner: E[int64], more: string } -> E[string]
    P { left: T, right: T } -> E[tuple[T, T]]
    End

enum L[T]:
    One { value: T }
    Many { items: list[T] } -> L[list[T]]
    Table { keys: map[string, T] } -> L[map[string, T]]
    Kind { small: Small } -> L[bool]
    Nil

type Small = int32 where 0 <= value <= 9

record Big[T]:
    a1: int64
    a2: int64
    a3: int64
    a4: int64
    a5: int64
    a6: int64
    a7: int64
    a8: int64
    a9: int64
    b1: L[T]
    b2: L[list[T]]
    b3: string
    b4: string
    b5: string
    b6: string
    b7: E[int64]
    b8: E[string]
    b9: int64

enum Hold[T]:
    Big1 { big: Big[T], more: list[T] } -> Hold[list[T]]
    Small1 { x: T }

fn text_of[T](h: Hold[T], x: T) -> T:
    return match h:
        Big1 { big: Big { a1, b1: One { value }, b3 }, more } => [value, ...more]
        Big1 { big } => [...x, ...x]
        Small1 { x: y } => y

pure fn build(n: int64) -> L[list[int64]]:
    return n > 2 ? L.Many { items: [n, n + 1] } : L.One { value: [n] }

pure fn tables() -> list[L[map[string, int32]]]:
    return [L.Table { keys: {'a': 1} }, L.One { value: {'b': 2} }, L.Nil]

const BUILT = comptime build(3)
const TABLES = comptime tables()
const SMALL: L[bool] = comptime small(4)

pure fn small(n: int32) -> L[bool]:
    return L.Kind { small: Small(n) }

fn show[T](l: L[T], x: T) -> T:
    return match l:
        One { value } => value
        Many { items } => [...items, ...x]
        Table { keys } => keys
        Kind { small } => small > 3
        Nil => x

fn main() -> None:
    let a: E[int64] = E.N { value: 4 }
    let b: E[int64] = E.F { value: 1.5, text: 'x' }
    print(a < b)
    print(E.W { inner: a, more: 'a' } < E.W { inner: a, more: 'b' })
    let list_of: list[E[int64]] = [b, E.End, a]
    list_of.sort()
    print(list_of)
    let p = E.P { left: 1, right: 2 }
    print(p.compare(E.P { left: 1, right: 1 }))
    let l = L.Many { items: [1, 2] }
    let k = l.clone()
    print(k == l)
    print(k)
    print(BUILT)
    print(show(BUILT, [int64(9)]))
    print(TABLES)
    print(SMALL)
    print(show(SMALL, false))
    let big = Big { a1: 1, a2: 2, a3: 3, a4: 4, a5: 5, a6: 6, a7: 7, a8: 8, a9: 9, b1: L.One { value: 'v' }, b2: L.Many { items: ['w'] }, b3: 'b3', b4: 'b4', b5: 'b5', b6: 'b6', b7: a, b8: E.W { inner: b, more: 'm' }, b9: 9 }
    let h = Hold.Big1 { big: big, more: ['q'] }
    print(h)
    print(text_of(h, ['z']))
    print(text_of(Hold.Big1 { big: Big[string] { ...big, b1: L.Nil }, more: ['q'] }, ['z']))
    print(h.clone() == h)
    print(hash(big.b7) == hash(a))
    print(big.b8)
    let long: list[L[list[int32]]] = [
        L.Many { items: [0, 1] },
        L.One { value: [1] },
        L.One { value: [2] },
        L.Many { items: [3, 1] },
        L.One { value: [4] },
        L.One { value: [5] },
        L.Many { items: [6, 1] },
        L.One { value: [7] },
        L.One { value: [8] },
        L.Many { items: [9, 1] },
        L.One { value: [10] },
        L.One { value: [11] },
        L.Many { items: [12, 1] },
        L.One { value: [13] },
        L.One { value: [14] },
        L.Many { items: [15, 1] },
        L.One { value: [16] },
        L.One { value: [17] },
        L.Many { items: [18, 1] },
        L.One { value: [19] },
        L.One { value: [20] },
        L.Many { items: [21, 1] },
        L.One { value: [22] },
        L.One { value: [23] },
        L.Many { items: [24, 1] },
        L.One { value: [25] },
        L.One { value: [26] },
        L.Many { items: [27, 1] },
        L.One { value: [28] },
        L.One { value: [29] },
        L.Many { items: [30, 1] },
        L.One { value: [31] },
        L.One { value: [32] },
        L.Many { items: [33, 1] },
        L.One { value: [34] },
        L.One { value: [35] },
        L.Many { items: [36, 1] },
        L.One { value: [37] },
        L.One { value: [38] },
        L.Many { items: [39, 1] },
        L.One { value: [40] },
        L.One { value: [41] },
        L.Many { items: [42, 1] },
        L.One { value: [43] },
        L.One { value: [44] },
        L.Many { items: [45, 1] },
        L.One { value: [46] },
        L.One { value: [47] },
        L.Many { items: [48, 1] },
        L.One { value: [49] },
        L.One { value: [50] },
        L.Many { items: [51, 1] },
        L.One { value: [52] },
        L.One { value: [53] },
        L.Many { items: [54, 1] },
        L.One { value: [55] },
        L.One { value: [56] },
        L.Many { items: [57, 1] },
        L.One { value: [58] },
        L.One { value: [59] },
        L.Many { items: [60, 1] },
        L.One { value: [61] },
        L.One { value: [62] },
        L.Many { items: [63, 1] },
        L.One { value: [64] },
        L.One { value: [65] },
        L.Many { items: [66, 1] },
        L.One { value: [67] },
        L.One { value: [68] },
        L.Many { items: [69, 1] },
        L.One { value: [70] },
        L.One { value: [71] },
        L.Many { items: [72, 1] },
        L.One { value: [73] },
        L.One { value: [74] },
        L.Many { items: [75, 1] },
        L.One { value: [76] },
        L.One { value: [77] },
        L.Many { items: [78, 1] },
        L.One { value: [79] },
        L.One { value: [80] },
        L.Many { items: [81, 1] },
        L.One { value: [82] },
        L.One { value: [83] },
        L.Many { items: [84, 1] },
        L.One { value: [85] },
        L.One { value: [86] },
        L.Many { items: [87, 1] },
        L.One { value: [88] },
        L.One { value: [89] },
        L.Many { items: [90, 1] },
        L.One { value: [91] },
        L.One { value: [92] },
        L.Many { items: [93, 1] },
        L.One { value: [94] },
        L.One { value: [95] },
        L.Many { items: [96, 1] },
        L.One { value: [97] },
        L.One { value: [98] },
        L.Many { items: [99, 1] },
    ]
    let total: int64 = 0
    for item in long:
        total += len(show(item, [0, 0]))
    print(total)
    print(long.get(99))
    print(long.get(98))
    let kinds: list[L[bool]] = [
        L.Nil,
        L.Kind { small: 1 },
        L.Nil,
        L.Kind { small: 3 },
        L.Nil,
        L.Kind { small: 5 },
        L.Nil,
        L.Kind { small: 7 },
        L.Nil,
        L.Kind { small: 9 },
        L.Nil,
        L.Kind { small: 1 },
        L.Nil,
        L.Kind { small: 3 },
        L.Nil,
        L.Kind { small: 5 },
        L.Nil,
        L.Kind { small: 7 },
        L.Nil,
        L.Kind { small: 9 },
        L.Nil,
        L.Kind { small: 1 },
        L.Nil,
        L.Kind { small: 3 },
        L.Nil,
        L.Kind { small: 5 },
        L.Nil,
        L.Kind { small: 7 },
        L.Nil,
        L.Kind { small: 9 },
        L.Nil,
        L.Kind { small: 1 },
        L.Nil,
        L.Kind { small: 3 },
        L.Nil,
        L.Kind { small: 5 },
        L.Nil,
        L.Kind { small: 7 },
        L.Nil,
        L.Kind { small: 9 },
        L.Nil,
        L.Kind { small: 1 },
        L.Nil,
        L.Kind { small: 3 },
        L.Nil,
        L.Kind { small: 5 },
        L.Nil,
        L.Kind { small: 7 },
        L.Nil,
        L.Kind { small: 9 },
        L.Nil,
        L.Kind { small: 1 },
        L.Nil,
        L.Kind { small: 3 },
        L.Nil,
        L.Kind { small: 5 },
        L.Nil,
        L.Kind { small: 7 },
        L.Nil,
        L.Kind { small: 9 },
        L.Nil,
        L.Kind { small: 1 },
        L.Nil,
        L.Kind { small: 3 },
        L.Nil,
        L.Kind { small: 5 },
        L.Nil,
        L.Kind { small: 7 },
        L.Nil,
        L.Kind { small: 9 },
        L.Nil,
        L.Kind { small: 1 },
        L.Nil,
        L.Kind { small: 3 },
        L.Nil,
        L.Kind { small: 5 },
        L.Nil,
        L.Kind { small: 7 },
        L.Nil,
        L.Kind { small: 9 },
    ]
    print(kinds.get(79))
    print(show(kinds.get(3), true))
