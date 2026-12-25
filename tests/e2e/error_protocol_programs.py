"""Programs that hold errors of several types as `Error`, with what each one prints."""

# One function that fails with five kinds of error.
MIXED = """import std.files.fs as fs
from std.files.io import IoError
enum Reason:
    NotFound
    Denied { user: string }
record LoadError:
    message: string
    reason: Reason
class Heavy:
    pub message: string
    pub items: list[int32] = [1, 2]
    pub fn new(message: string):
        self.message = message
class Heavier(Heavy):
    pub n: int32 = 4
    pub fn new(message: string):
        super(message)
fn parse_size(t: string) -> Result[int32, LoadError]:
    return t == 'x' ? Err(LoadError { message: 'bad x', reason: Reason.Denied { user: 'bob' } }) : Ok(5)
fn load(n: int32) -> Result[int32, Error]:
    if n == 0:
        let text = try fs.read_text('/nope/x')
        return Ok(1)
    if n == 1:
        return Err(LoadError { message: 'empty', reason: Reason.NotFound })
    if n == 2:
        return Err(Heavy('heavy'))
    if n == 3:
        return Err(Heavier('heavier'))
    if n == 4:
        let h: Heavy = Heavier('via base')
        return Err(h)
    return Ok(try parse_size(n == 5 ? 'x' : 'y'))
fn describe(error: Error) -> string:
    if error is IoError:
        return `io: {error.reason}`
    return match error:
        LoadError { reason: Reason.Denied { user } } => `{user} may not`
        found: LoadError => `load {found.message}`
        h: Heavier => `heavier {h.n} {h.items}`
        Heavy { message } => `heavy {message}`
        _ => error.message
fn main() -> None:
    let kept: list[Error] = []
    for n in 0..7:
        let got = load(n)
        match got:
            Ok(v) => print(v)
            Err(e) => print(describe(e))
        match load(n):
            Err(LoadError { message }) => print(`nested {message}`)
            Err(h: Heavy) => print(h.items.len())
            Ok(v) => print(v)
            _ => print('other')
        match got:
            Err(e) => kept.append(e)
            _ => print('-')
    print(kept.len())
    let l: Option[LoadError] = None
    for k in kept:
        if k is not LoadError:
            continue
        l := k
        print(k.reason)
    print(l)
    print(kept.contains(LoadError { message: 'empty', reason: Reason.NotFound }))
    let s: set[Error] = {}
    for k in kept:
        s.add(k)
        s.add(k)
    print(s.len())
"""
MIXED_OUTPUT = """io: NotFound
other
load empty
nested empty
heavy heavy
2
heavier 4 [1, 2]
2
heavier 4 [1, 2]
2
bob may not
nested bad x
5
5
-
6
NotFound
Denied { user: bob }
LoadError { message: bad x, reason: Denied { user: bob } }
true
6
"""

# Try blocks.
CATCH = """record A:
    message: string
    n: list[int32]
record B:
    message: string
fn a(x: int32) -> Result[int32, A]:
    return x == 0 ? Err(A { message: 'a', n: [1] }) : Ok(x)
fn b(x: int32) -> Result[int32, B]:
    return x == 1 ? Err(B { message: 'b' }) : Ok(x)
fn f(x: int32) -> Result[int32, Error]:
    try:
        let p = try a(x)
        let q = try b(x)
        print(p + q)
    catch e:
        print(e.message)
        if e is A:
            print(e.n)
        return Err(e)
    finally:
        print('fin')
    return Ok(1)
fn g(x: int32) -> Result[int32, Error]:
    try:
        let p = try a(x)
        let q = try b(x)
        print(p + q)
    catch A { n }:
        print(n)
    catch o:
        print(o.message)
    return Ok(1)
fn main() -> None:
    for x in 0..3:
        print(f(x))
        print(g(x))
"""
CATCH_OUTPUT = """a
[1]
fin
Err(A { message: a, n: [1] })
[1]
Ok(1)
b
fin
Err(B { message: b })
b
Ok(1)
4
fin
Ok(1)
4
Ok(1)
"""

# Generic records and classes, also through a subclass.
GENERIC = """record Box[T]:
    message: string
    v: T
class Hold[T]:
    pub message: string
    pub v: T
    pub fn new(message: string, v: T):
        self.message = message
        self.v = v
fn kind(e: Error) -> string:
    return match e:
        b: Box[int32] => `box int {b.v}`
        Box { v }: Box[string] => `box string {v}`
        h: Hold[string] => `hold {h.v}`
        _ => 'none'
fn has[T](e: Error, x: T) -> bool:
    return e is Box[T]
class Sub(Hold[string]):
    pub k: int32 = 0
    pub fn new(message: string, v: string):
        super(message, v)
class Gen[U, W](Hold[W]):
    pub u: U
    pub fn new(message: string, v: W, u: U):
        super(message, v)
        self.u = u
fn main() -> None:
    print(kind(Sub('m', 'sub')))
    print(kind(Gen('m', 'gen', 4)))
    print(kind(Gen('m', 4, 'gen')))
    print(kind(Box[int32] { message: 'm', v: 3 }))
    print(kind(Box[string] { message: 'm', v: 's' }))
    print(kind(Box[bool] { message: 'm', v: true }))
    print(kind(Hold('m', 's')))
    print(kind(Hold('m', 3)))
    print(has(Box[bool] { message: 'm', v: true }, false))
    print(has(Box[bool] { message: 'm', v: true }, 1))
"""
GENERIC_OUTPUT = """hold sub
hold gen
none
box int 3
box string s
none
hold s
none
true
false
"""

# A record with more parts than the compiler copies one by one.
BIG = """record Big:
    message: string
    a: tuple[int64, int64, int64, int64, int64, int64, int64, int64, int64, int64, int64, int64, int64, int64, int64, int64, int64, string]
    l: list[string]
fn mk() -> Error:
    return Big { message: 'm', a: (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 'z'), l: ['p', 'q'] }
fn r() -> Result[int32, Big]:
    return Err(Big { message: 'k', a: (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 'y'), l: [] })
fn t() -> Result[int32, Error]:
    return Ok(try r())
fn main() -> None:
    let e = mk()
    if e is Big:
        print(e.a)
        let c = e
        print(c.l)
    print(mk() is Big)
    match mk():
        Big { a, l } => print(l)
        _ => print('-')
    let h = match t():
        Err(b: Big) => b
        _ => Big { message: '', a: (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 'z'), l: [] }
    print(h.a)
"""
BIG_OUTPUT = """(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, z)
[p, q]
true
[p, q]
(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, y)
"""

# Every place that narrows a value.
NARROW = """record A:
    message: string
    n: list[int32]
class K:
    pub message: string
    pub c: int32 = 0
    pub fn new(message: string):
        self.message = message
    pub fn up(self) -> int32:
        self.c := self.c + 1
        return self.c
fn early(e: Error) -> int32:
    if e is not K:
        return -1
    return e.up()
fn both(e: Error) -> bool:
    return e is A and e.n.len() > 1
fn tern(e: Error) -> string:
    return e is A ? `{e.n}` : e.message
fn chain(e: Option[Error]) -> string:
    if e is not Error:
        return 'nothing'
    if e is A:
        return `{e.n}`
    else if e is K:
        return `k {e.c}`
    return e.message
fn mk(x: int32) -> Error:
    if x == 0:
        return A { message: 'a', n: [1, 2] }
    return K('k')
fn opt[T](e: Error, x: list[T]) -> string:
    match e:
        A { n: [a, ...rest] } => print(rest)
        A { n } => print('empty')
        k: K if k.c > 0 => print('used')
        k: K => print(k.c)
        _ => print('?')
    return ''
fn main() -> None:
    let k = K('kk')
    let e: Error = k
    print(early(e))
    print(early(e))
    print(k.c)
    print(both(mk(0)))
    print(tern(mk(0)))
    print(tern(mk(1)))
    print(chain(mk(0)))
    print(chain(e))
    print(chain(None))
    opt(mk(0), [1])
    opt(mk(1), [1])
    opt(e, [1])
    let f = lambda x: Error => x is K ? x.up() : 0
    print(f(e))
    let es: list[Error] = [mk(0), mk(1), e]
    let ns = es.len()
    print(ns)
    let m: Error = mk(0)
    if m is A:
        print(m.n)
        m := mk(1)
        print(m.message)
    print(m is K)
    let g = lambda => mk(0) is A
    print(g())
    loop m is K:
        print(m.up())
        m := mk(0)
    print(m.message)
"""
NARROW_OUTPUT = """1
2
2
true
[1, 2]
k
[1, 2]
k 2
nothing
[2]
0
used
3
3
[1, 2]
k
true
true
1
a
"""

# Functions that run as a coroutine.
EFFECTS = """effect Ask:
    fn q() -> string:
        ...
record A:
    message: string
fn fail(t: string) -> Result[string, A]:
    return t == 'n' ? Err(A { message: t }) : Ok(t)
fn run() -> Result[string, Error] & {Ask}:
    let x = perform Ask.q()
    let y = try fail(x)
    let z = perform Ask.q()
    return Ok(z)
fn who(e: Error) -> string & {Ask}:
    if e is A:
        let q = perform Ask.q()
        return `{e.message}{q}`
    return perform Ask.q()
fn main() -> None:
    let r = handle run():
        effect Ask.q() => resume 'n'
    print(r)
    let s = handle who(A { message: 'w' }):
        effect Ask.q() => resume 'n'
    print(s)
"""
EFFECTS_OUTPUT = """Err(A { message: n })
wn
"""

# Base classes, one of them abstract.
BASES = """class A:
    pub message: string
    pub fn new(message: string):
        self.message = message
class B(A):
    pub fn new(message: string):
        super(message)
abstract class Base:
    pub message: string
    pub fn new(message: string):
        self.message = message
    fn k(self) -> int32:
        ...
class C(Base):
    pub fn new(message: string):
        super(message)
    pub override fn k(self) -> int32:
        return 7
fn f(e: Error) -> int32:
    return e is Base ? e.k() : 0
fn main() -> None:
    print(f(C('c')))
    print(f(B('c')))
    let b: Error = B('b')
    print(b is A)
    print(b is B)
    let a: Error = A('b')
    print(a is B)
"""
BASES_OUTPUT = """7
0
true
true
false
"""

# The error of a worker.
WORKER = """import std.concurrent.worker as worker
from std.concurrent.worker import WorkerError
record Bad:
    message: string
    n: list[int32]
fn job(x: int32) -> Result[int32, Bad]:
    return x == 0 ? Err(Bad { message: 'bad', n: [1] }) : Ok(x)
async fn run(x: int32) -> Result[int32, Error]:
    let w = try worker.spawn(job, x)
    let r = try await worker.join(w)
    return Ok(try r)
async fn main() -> None:
    match await run(0):
        Err(b: Bad) => print(b.n)
        Err(w: WorkerError) => print(w.reason)
        _ => print('no')
    print(await run(4))
"""
WORKER_OUTPUT = """[1]
Ok(4)
"""

# The types of std.
STD = """import std.files.fs as fs
from std.files.io import buffer, IoError, IoReason, Buffer
from std.numbers.matrix import MatrixError
import std.numbers.matrix as matrix
from std.data.collections import PersistentVector, PersistentMap, PersistentSet
fn mk[T: Default]() -> T:
    return T.default()
fn msg[E: Error](e: E) -> string:
    return e.message
fn shut[E, C: Closeable[E]](c: C) -> Result[None, E]:
    return c.close()
fn sz[T: Sized](x: T) -> int64:
    return x.len()
fn dyn(c: Closeable[IoError]) -> Result[None, IoError]:
    return c.close()
fn main() -> Result[None, Error]:
    print(mk[PersistentVector[int32]]().append(3).to_list())
    print(mk[PersistentMap[string, int32]]().set('a', 1).to_map())
    print(mk[PersistentSet[int32]]().add(1).to_set())
    let b = mk[Buffer]()
    try b.write('abc')
    print(sz(b))
    print(try b.text())
    let f = try fs.temp_file()
    print(shut[IoError, fs.File](f))
    let g = try fs.temp_file()
    print(dyn(g))
    print(msg(IoError { reason: IoReason.Closed, message: 'hey' }))
    let e: Error = IoError { reason: IoReason.Closed, message: 'hey' }
    print(e is IoError)
    print(e is MatrixError)
    let m = try matrix.from_nested([[1, 2], [3]])
    return Ok(None)
"""
STD_OUTPUT = """[3]
{a: 1}
{1}
3
abc
Ok(None)
Ok(None)
hey
true
false
"""

# Async functions and the end of main.
ASYNC = """import std.files.io as io
from std.files.io import IoError
record A:
    message: string
async fn f(x: int32) -> Result[int32, Error]:
    if x == 1:
        return Err(A { message: 'a1' })
    let d = try await io.read_bytes('/nope/y')
    return Ok(1)
async fn main() -> Result[None, Error]:
    print(await f(1))
    match await f(2):
        Err(i: IoError) => print(i.reason)
        _ => print('no')
    let v = try await f(1)
    return Ok(None)
"""
ASYNC_OUTPUT = """Err(A { message: a1 })
NotFound
"""

# Types of another module.
MODULE_USER = """import errs
from errs import Low as Small, Base, text
from std.files.io import IoError
class Sub(Base):
    pub fn new(message: string):
        super(message)
record Mine:
    message: string
fn run() -> Result[int32, Error]:
    return Ok(try errs.low())
fn main() -> None:
    match run():
        Err(Small { level }) => print(level)
        _ => print('no')
    match run():
        Err(e: errs.Low) => print(e.message)
        _ => print('no')
    match errs.read():
        Err(e: IoError) => print(e.reason)
        _ => print('no')
    print(errs.is_low(Mine { message: 'm' }))
    print(errs.is_low(Small { message: 'm', level: 1 }))
    print(errs.is_base(Sub('s')))
    print(text(Sub('s')))
    print(text(Mine { message: 'm' }))
    let e: Error = Sub('q')
    print(e is errs.Base)
    print(e is Base)
    print(e is Sub)
"""
MODULE_USER_OUTPUT = """2
low
NotFound
false
true
true
base s
other
true
true
true
"""

# Conversions in the generic functions of another module.
GENERIC_MODULE_USER = """import mm
import std.files.fs as fs
record Mine:
    message: string
record G[T]:
    message: string
    v: T
class C:
    pub message: string
    pub fn new(message: string):
        self.message = message
fn f() -> Result[int32, Mine]:
    return Err(Mine { message: 'm' })
fn main() -> None:
    print(mm.widen(f()))
    print(mm.widen(fs.read_text('/nope')))
    print(mm.box(Mine { message: 'k' }).message)
    print(mm.box(G[int32] { message: 'g', v: 1 }) is G[int32])
    print(mm.box(C('c')) is C)
"""
GENERIC_MODULE_USER_OUTPUT = """Err(Mine { message: m })
Err(IoError { reason: NotFound, message: read_text '/nope': No such file or directory })
k
true
true
"""

ERRORS_MODULE = """module errs
import std.files.fs as fs
export record Low:
    message: string
    level: int32
export class Base:
    pub message: string
    pub fn new(message: string):
        self.message = message
export fn is_low(error: Error) -> bool:
    return error is Low
export fn is_base(error: Error) -> bool:
    return error is Base
export fn low() -> Result[int32, Low]:
    return Err(Low { message: 'low', level: 2 })
export fn read() -> Result[string, Error]:
    return Ok(try fs.read_text('/nope/x'))
export fn text(error: Error) -> string:
    return match error:
        Low { level } => `low {level}`
        b: Base => `base {b.message}`
        _ => 'other'
"""

WIDEN_MODULE = """module mm
export fn widen[T, E: Error](r: Result[T, E]) -> Result[T, Error]:
    return Ok(try r)
export fn box[E: Error](e: E) -> Error:
    return e
"""
