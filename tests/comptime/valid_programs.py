"""Valid programs that use a `comptime` value where a rule of the analysis reads the value of a literal.

A check that has no value has to accept each of them, and a build has to compile it.
"""

_DECLARATIONS = """type Port = int32 where 1 <= value <= 65535
type Low = Port where value < 1024
type Ratio = float64 where 0.0 <= value <= 1.0
type Name = string where len(value) > 0
type Yes = bool where value
pure fn twice(n: int32) -> int32:
    return n * 2
pure fn wide(n: int64) -> int64:
    return n * 2
pure fn half(x: float64) -> float64:
    return x / 2.0
pure fn text(n: int32) -> string:
    return 'ab'
pure fn yes(n: int32) -> bool:
    return n > 0
fn table() -> array[int32, 3]:
    return ![1, 2, 3]
fn port(p: Port) -> int32:
    return p + 1
fn small(n: int8) -> int8:
    return n
fn positive(n: int32) -> int32:
    requires n > 0
    return n
fn picked(n: int64 = comptime twice(3)) -> int64:
    return n
record Box:
    size: int8
    invariant size > 0
class Server:
    pub p: Port
    fn new(p: Port):
        self.p = p
"""
_PROGRAMS = {
    "refinement const": """
const P: Port = comptime twice(35)
""",
    "refinement low": """
const P: Low = comptime twice(35)
""",
    "refinement neg": """
type Neg = int32 where value < 0
const P: Neg = -comptime twice(35)
""",
    "refinement via const": """
const N = comptime twice(35)
const P: Port = N
const Q: Port = N * 2
""",
    "refinement float": """
const P: Ratio = comptime half(1.0)
""",
    "refinement string": """
const P: Name = comptime text(1)
""",
    "refinement bool": """
const P: Yes = comptime yes(1)
""",
    "refinement arg": """
fn go() -> int32:
    return port(comptime twice(4))
""",
    "refinement return": """
fn go() -> Port:
    return comptime twice(4)
""",
    "refinement tern": """
fn go(b: bool) -> Port:
    return b ? comptime twice(4) : 5
""",
    "refinement list": """
fn go() -> int32:
    let xs: list[Port] = [comptime twice(4), 2]
    return xs.get(0)
""",
    "refinement array": """
fn go() -> int32:
    let xs: array[Port, 2] = ![comptime twice(4), 2]
    return xs.get(0)
""",
    "refinement class": """
fn go() -> int32:
    return Server(comptime twice(4)).p
""",
    "refinement coalesce": """
fn go(p: Option[Port]) -> Port:
    return p ?? comptime twice(4)
""",
    "refinement match": """
fn go(n: int32) -> Port:
    return match n:
        1 => comptime twice(4)
        _ => 3
""",
    "refinement results": """
fn mk() -> array[Port, 2]:
    return ![Port(4), Port(5)]
const P: array[int32, 2] = comptime mk()
""",
    "int8 const": """
const N: int8 = comptime twice(4)
""",
    "int8 expr": """
const N: int8 = comptime twice(4) + 1
""",
    "int8 let": """
fn go() -> int8:
    let n: int8 = comptime twice(4)
    n := comptime twice(5)
    return n
""",
    "int8 int64": """
const N: int8 = comptime wide(4)
const M: int32 = comptime wide(4)
""",
    "int8 array": """
const N: array[int8, 2] = ![comptime twice(4), 1]
""",
    "int8 default": """
fn go() -> int64:
    return picked()
""",
    "float from int": """
const N: float64 = comptime twice(4)
""",
    "array len": """
const A: array[int32, comptime twice(2)] = ![1, 2, 3, 4]
""",
    "array len neg": """
const A: array[int32, 5 - comptime twice(2)] = ![1]
""",
    "array len via": """
const N = comptime twice(2)
const A: array[int32, N] = ![1, 2, 3, 4]
fn g(a: array[int32, N + 1]) -> int64:
    return a.len()
fn go() -> int64:
    return g(![1, 2, 3, 4, 5])
""",
    "array both": """
const N = comptime twice(2)
fn g(a: array[int32, N]) -> int32:
    return a.get(0)
fn go() -> int32:
    let a: array[int32, 4] = ![1, 2, 3, 4]
    let b: array[int32, comptime twice(2)] = a
    return g(b)
""",
    "array index": """
const T = comptime table()
fn go() -> int32:
    return T.get(comptime twice(1)) + [1, 2, 3].get(comptime twice(1))
""",
    "zero div": """
fn go(n: int32) -> int32:
    return n // comptime twice(4) + n % comptime twice(4)
""",
    "zero div const": """
const Z = comptime twice(4)
const Y: int8 = 100 // Z
const X: int8 = 100 % Z
const W: int8 = Z // 3
""",
    "range step": """
fn go() -> int32:
    let total = 0
    for i in range(0, 10, comptime twice(1)):
        total += i
    return total
""",
    "match subject": """
fn go() -> int32:
    return match comptime twice(1):
        2 => 5
        _ => 6
""",
    "matrix int elem": """
fn go() -> int32:
    let m: Matrix[int32] = m![[comptime twice(2), 1], [3, 4]]
    return m.sum()
""",
    "matrix shape": """
import std.numbers.matrix as matrix
fn go() -> float64:
    let m = matrix.zeros([comptime twice(1), 2]) + m![[1.0, 2.0], [3.0, 4.0]]
    let k = m.reshape([comptime twice(2)])
    return m.sum()
""",
    "plusplus": """
fn go() -> int32:
    let n = comptime twice(2)
    n++
    let a: array[int8, 1] = ![n]
    return a.get(0)
""",
    "array list args": """
const N = comptime twice(1)
fn g(xs: list[array[int32, 2]]) -> int64:
    return xs.len()
fn h(a: array[int32, N]) -> list[array[int32, N]]:
    return [a]
fn go() -> int64:
    let ys = h(![1, 2])
    let k = g(ys) + 1
    return k
""",
    "array generic list": """
const N = comptime twice(1)
fn first[T](a: list[T], b: T) -> T:
    return a.get(0)
fn go() -> int32:
    let a: array[int32, N] = ![1, 2]
    let b: array[int32, 2] = ![1, 2]
    return first([a], b).get(0) + first([b], a).get(0)
""",
    "array option": """
const N = comptime twice(1)
fn g(a: Option[array[int32, 2]]) -> bool:
    return a is None
fn go(a: array[int32, N]) -> bool:
    return g(a)
""",
    "array ternary": """
const N = comptime twice(1)
fn go(c: bool, a: array[int32, N], b: array[int32, 2]) -> int32:
    let d = c ? a : b
    return d.get(0)
""",
    "array list lit": """
const N = comptime twice(1)
fn go(a: array[int32, N], b: array[int32, 2]) -> int64:
    let d = [a, b]
    return d.len()
""",
    "array field": """
const N = comptime twice(1)
record R:
    a: array[int32, N]
fn go(b: array[int32, 2]) -> int32:
    return R{a: b}.a.get(0)
""",
    "array class": """
const N = comptime twice(1)
class K:
    pub a: array[int32, N]
    fn new(a: array[int32, 2]):
        self.a = a
class L(K):
    fn new(a: array[int32, 2]):
        super(a)
fn go(b: array[int32, 2]) -> int32:
    return L(b).a.get(0)
""",
    "array callable": """
const N = comptime twice(1)
fn g(a: array[int32, N]) -> int32:
    return a.get(0)
fn go(b: array[int32, 2]) -> int32:
    let f: Callable[array[int32, 2], int32] = g
    return f(b)
""",
    "array map": """
const N = comptime twice(1)
fn go(b: array[int32, 2]) -> int64:
    let f: map[string, array[int32, N]] = {'a': b}
    let g: map[string, array[int32, 2]] = f
    return g.len()
""",
    "array nested2": """
const N = comptime twice(1)
fn go(b: array[int32, 2]) -> int32:
    let f: array[array[int32, N], 2] = ![b, b]
    let g: array[array[int32, 2], N] = f
    return g.get(1).get(1)
""",
    "array union": """
const N = comptime twice(1)
fn g(a: list[array[int32, 2]]) -> int32:
    return 1
fn go(a: array[int32, N]) -> int32:
    return g([a])
""",
    "array result type": """
const N = comptime twice(1)
fn g(a: array[int32, N]) -> Result[array[int32, N], string]:
    return Ok(a)
fn go(a: array[int32, 2]) -> Result[array[int32, 2], string]:
    let b = try g(a)
    return Ok(b)
""",
    "array protocol": """
const N = comptime twice(1)
protocol P:
    fn run(self, a: array[int32, 2]) -> int32:
        ...
class K:
    pub n: int32 = 1
    pub fn run(self, a: array[int32, N]) -> int32:
        return a.get(0)
fn g(p: P) -> int32:
    return p.run(![1, 2])
fn go() -> int32:
    return g(K())
""",
    "array override": """
const N = comptime twice(1)
class K:
    pub n: int32 = 1
    pub fn run(self, a: array[int32, 2]) -> int32:
        return a.get(0)
class L(K):
    pub override fn run(self, a: array[int32, N]) -> int32:
        return 1
""",
    "array matrix": """
import std.numbers.matrix as matrix
const N = comptime twice(1)
fn go(a: array[float64, N]) -> float64:
    let m = (m![0.0, 0.0] + m![1.0, 1.0]) + m![1.0, 2.0]
    return m.sum()
""",
    "minus": """
const A: int8 = -(-comptime twice(4))
const B: int8 = comptime twice(4)
const F: int8 = (comptime twice(4) + 1) * 2 - comptime twice(3) % 4
""",
    "destructure const": """
const (A, B) = (comptime twice(4), 2)
const E: int8 = A
const D: array[int32, B] = ![1, 2]
""",
    "chained value": """
type Even = int32 where value % 2 == 0
type Big = Even where value > 6 and twice(value) > 3
const B: Big = comptime twice(4)
const G: Even = B
""",
    "refinement record": """
record Conf:
    port: Port
fn go() -> int32:
    return Conf{port: comptime twice(4)}.port
""",
    "refinement default": """
fn d(p: Port = comptime twice(4)) -> int32:
    return p
fn go() -> int32:
    return d()
""",
    "refinement char": """
pure fn first() -> char:
    return c'a'
type Letter = char where value != c'b'
const L: Letter = comptime first()
""",
    "compare": """
fn go(n: int64) -> bool:
    return n > int64(comptime twice(4)) and comptime twice(3) == 6
""",
    "paths with equal values": """
fn go(c: bool, o: Option[int32]) -> int8:
    let a = comptime twice(2)
    if c:
        a := 4
    let b = 4
    if c and o is None:
        b := comptime twice(2)
    let d = 4
    let e = c ? d++ : 4
    d := comptime twice(2)
    let f = match a:
        1 => d
        _ => 4
    match a:
        1 => d := 4
        _ => d := comptime twice(2)
    let kept: array[int8, 3] = ![a, b, d]
    return kept.get(0)
""",
    "parts of a value": """
record Crate[T]:
    item: T
enum Mark:
    Empty
    At { port: Port, box: Crate[string] }
fn mark() -> Mark:
    return Mark.At { port: 80, box: Crate { item: 'a' } }
fn boxes() -> map[string, list[Crate[int32]]]:
    return {'a': [Crate { item: 1 }]}
fn sizes() -> tuple[int32, string, tuple[int64, bool]]:
    return (twice(2), text(1), (3, true))
const (A, B, (C, _)) = comptime sizes()
const D: array[int32, A] = ![1, 2, 3, 4]
const E: array[int32, C] = ![1, 2, 3]
const F: tuple[int32, string] = (comptime twice(1), B)
fn go(m: Mark = comptime mark()) -> int8:
    const (x, y) = comptime (twice(3), 'q')
    let small: int8 = x
    for box in comptime boxes().get('a', []):
        print(box.item)
    let found: Option[Crate[string]] = match comptime mark():
        Mark.At { box } => box
        Mark.Empty => None
    let every: list[Crate[int32]] = [...(comptime [Crate { item: 1 }])]
    print(every)
    return small
""",
    "a record that satisfies a condition": """
record Span:
    low: int32
    high: int32
    invariant low <= high
type Wide = Span where twice(value.high - value.low) > 5
pure fn rising(x: tuple[int32, int32]) -> bool:
    let (a, b) = x
    return a < b
type Rising = tuple[int32, int32] where rising(value)
fn span(high: int32) -> Span:
    return Span { low: 1, high: high }
const A: Wide = comptime span(9)
const B: Wide = comptime span(8)
const C: Rising = comptime (1, 2)
""",
    "chained comparison": """
fn go() -> int8:
    let n = 5
    let m = 5
    if 1 < comptime twice(2) < n++ and 9 < comptime twice(2) < m++:
        print(n)
    let sizes: array[int32, n] = ![1, 2, 3, 4, 5, 6]
    let others: array[int32, m] = ![1, 2, 3, 4, 5]
    let kept: array[int8, 2] = ![n, m]
    return kept.get(0)
""",
}
VALID_PROGRAMS = {
    name: f"{_DECLARATIONS}{program}\nfn main() -> None:\n    print(1)\n" for name, program in _PROGRAMS.items()
}
