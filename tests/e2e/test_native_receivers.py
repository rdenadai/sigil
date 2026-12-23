"""A call or a field of the value of an expression evaluates that expression once."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_a_chained_receiver_runs_once_wherever_its_result_converts(tmp_path: Path) -> None:
    # docs/examples/03-advanced/16-protocols.sl
    run_with_asan(
        tmp_path,
        """record R:
    s: string
    n: int32
protocol Named:
    fn name(self) -> string:
        ...
protocol HasN:
    n: int32
class Tag:
    pub s: string = `s {1}`
    fn name(self) -> string:
        return self.s
    fn me(self) -> Tag:
        return self
    fn proto(self) -> Named:
        return Tag()
    fn num(self) -> int32:
        return 1
    fn big(self) -> float32:
        return 1.5
    fn text(self) -> string:
        return `text {1}`
    fn opt(self) -> Option[string]:
        return `opt {1}`
    fn optn(self) -> Option[int32]:
        return 3
    fn res(self) -> Result[int32, string]:
        return Err(`err {1}`)
    fn rec(self) -> R:
        return R { s: `rec {1}`, n: 2 }
    fn un(self) -> Union[int32, string]:
        return `un {1}`
    fn cx(self) -> complex:
        return 1i
    fn items(self) -> list[string]:
        return [`i {1}`]
    fn itemsn(self) -> list[int32]:
        return [1]
fn cls() -> Tag:
    print('cls')
    return Tag()
fn failed(r: Result[int64, string]) -> string:
    return match r:
        Ok(x) => 'ok'
        Err(e) => e
fn take(n: Named) -> string:
    return n.name()
fn show(u: Union[int32, string, bool]) -> string:
    return match u:
        s: string => s
        _ => 'other'
async fn later() -> Option[string]:
    return cls().me().text()
fn ret() -> Named:
    return cls().me()
fn retr() -> Result[int64, string]:
    return cls().me().res()
fn early() -> Result[int32, string]:
    let a: Option[int32] = try cls().me().res()
    return Ok(1)
async fn main() -> None:
    let a: Option[string] = cls().me().text()
    print(a ?? 'x')
    let b: Option[int64] = cls().num()
    print(b ?? 0)
    let c: Named = cls().me().proto()
    print(c.name())
    let d: Named = cls().me()
    print(d.name())
    print(take(cls().me()))
    print(take(cls().proto()))
    let e: Option[Named] = cls().me()
    print(e?.name() ?? 'x')
    let e2: Option[Named] = cls().me().proto()
    print(e2?.name() ?? 'x')
    let f: Union[int32, string, bool] = cls().me().text()
    print(show(f))
    let g: Union[int32, string, bool] = cls().me().un()
    print(show(g))
    let h: Option[Union[int32, string]] = cls().me().opt()
    print(h is None)
    let i: Option[float64] = cls().me().optn()
    print(i ?? 0.0)
    let j: Result[int64, string] = cls().me().res()
    print(failed(j))
    let k: HasN = cls().me().rec()
    print(k.n)
    let l: Option[HasN] = cls().me().rec()
    print(l is None)
    let m: Option[R] = cls().me().rec()
    print(m is None)
    let n: Option[complex] = cls().me().cx()
    print(n is None)
    let o: Union[complex, string] = cls().me().cx()
    print(o is complex)
    let p: Union[float64, string] = cls().me().big()
    print(p is float64)
    let q: list[Named] = [cls().me(), cls().proto()]
    print(len(q))
    let w = await later()
    print(w ?? 'x')
    print(ret().name())
    print(failed(retr()))
    let y = early()
    print(failed(y))
    let r: list[Option[string]] = cls().me().items()
    print(len(r))
    let s: Option[list[string]] = cls().me().items()
    print(s is None)
    let t: tuple[Option[string], Named] = (cls().me().text(), cls().me())
    let (t1, t2) = t
    print(t1 ?? 'x')
    print(`{cls().me().opt() ?? 'z'} {cls().me().text()}`)
    let u: Option[Tag] = cls().me()
    print(u?.text() ?? 'x')
    let z = (cls().me().num() |> abs())
    print(z)
""",
        "cls\ntext 1\ncls\n1\ncls\ns 1\ncls\ns 1\ncls\ns 1\ncls\ns 1\n"
        "cls\ns 1\ncls\ns 1\ncls\ntext 1\ncls\nun 1\ncls\nfalse\ncls\n3\n"
        "cls\nerr 1\ncls\n2\ncls\nfalse\ncls\nfalse\ncls\nfalse\ncls\ntrue\n"
        "cls\ntrue\ncls\ncls\n2\ncls\ntext 1\ncls\ns 1\ncls\nerr 1\ncls\n"
        "err 1\ncls\n1\ncls\nfalse\ncls\ncls\ntext 1\ncls\ncls\nopt 1 text 1\ncls\n"
        "text 1\ncls\n1\n",
    )


def test_a_chained_receiver_runs_once_in_every_expression(tmp_path: Path) -> None:
    # docs/examples/03-advanced/16-protocols.sl
    run_with_asan(
        tmp_path,
        """protocol Named:
    n: int32
    fn name(self) -> string:
        ...
    fn next(self) -> Named:
        ...
class Tag:
    pub n: int32 = 3
    pub k: Option[int32]
    fn name(self) -> string:
        return `t {self.n}`
    fn next(self) -> Named:
        return self
    fn me(self) -> Tag:
        return self
    fn add(self, x: int32) -> int32:
        return self.n + x
    fn items(self) -> list[Named]:
        return [self]
fn build(tag: string) -> Named:
    print(tag)
    return Tag()
fn cls(tag: string) -> Tag:
    print(tag)
    return Tag()
fn show(n: Named) -> string:
    return n.name()
fn main() -> None:
    let x = 1
    print(`{build('t1').next().name()}`)
    print(build('p1').next() |> show())
    print(cls('p2').me().next() |> show())
    print(build('c1').next().n == cls('c2').me().n)
    build('w1').next().next().n := 4
    build('w2').next().next().n++
    cls('w3').me().k := build('w4').next().n
    print(build('m1').next().next().next().next().next().name())
    let xs = cls('i1').me().items()
    print(cls('i2').me().items().len())
    let o: Option[Named] = build('o1')
    print(o?.next()?.name() ?? 'z')
    print(build('b1').next().n > 2 and build('b2').next().n > 5)
    let y = build('r1').next().n > 2 ? build('r2').next() : build('r3').next()
    let z = match build('s1').next().name():
        't 3' => cls('s2').me().next().name()
        _ => 'no'
    print(z)
""",
        "t1\nt 3\np1\nt 3\np2\nt 3\nc1\nc2\ntrue\nw1\nw2\nw3\n"
        "w4\nm1\nt 3\ni1\ni2\n1\no1\nt 3\nb1\nb2\nfalse\nr1\n"
        "r2\ns1\ns2\nt 3\n",
    )


def test_a_chained_receiver_runs_once_in_effectful_and_async_functions(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl
    run_with_asan(
        tmp_path,
        """effect Ask:
    fn ask() -> int32:
        ...
protocol Named:
    fn name(self) -> string:
        ...
protocol Linked:
    n: int32
    fn next(self) -> Named:
        ...
    fn link(self) -> Linked:
        ...
protocol Asker:
    fn get(self) -> int32 & {Ask}:
        ...
class Tag:
    pub n: int32 = 3
    fn name(self) -> string:
        return `t {self.n}`
class Link:
    pub n: int32 = 1
    pub tag: Tag = Tag()
    fn next(self) -> Named:
        return Tag()
    fn link(self) -> Linked:
        return self
    fn me(self) -> Link:
        return self
    fn asker(self) -> Asker:
        return Quest()
    fn getter(self) -> int32 & {Ask}:
        return perform Ask.ask() + self.n
class Quest:
    fn get(self) -> int32 & {Ask}:
        return perform Ask.ask() + 1
fn build(tag: string) -> Linked:
    print(tag)
    return Link()
fn cls(tag: string) -> Link:
    print(tag)
    return Link()
fn work() -> string & {Ask}:
    let a = perform Ask.ask()
    let b = build('e1').next().name()
    let c: Option[string] = build('e2').link().next().name()
    build('e3').link().n += a
    let d: Named = build('e4').next()
    let e: Option[Named] = cls('e5').me().next()
    let f = perform Ask.ask()
    return `{b} {c ?? 'x'} {d.name()} {a} {f}`
fn viaself() -> int32 & {Ask}:
    return cls('g1').getter()
fn chain() -> int32 & {Ask}:
    return cls('g3').me().getter()
fn viachain() -> int32 & {Ask}:
    return cls('g4').asker().get()
async fn later() -> string:
    let x = await other()
    return build('a1').link().next().name()
async fn other() -> Option[Named]:
    return cls('a2').me().next()
async fn main() -> None:
    let r = handle work():
        effect Ask.ask() => resume 3
    print(r)
    let s = handle viaself():
        effect Ask.ask() => resume 3
    print(s)
    let u = handle chain():
        effect Ask.ask() => resume 3
    print(u)
    let v = handle viachain():
        effect Ask.ask() => resume 3
    print(v)
    print(await later())
""",
        "e1\ne2\ne3\ne4\ne5\nt 3 t 3 t 3 3 3\ng1\n4\ng3\n4\ng4\n4\na2\na1\nt 3\n",
    )
