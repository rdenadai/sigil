"""Each member of a distributed junction converts to the parameter type like an ordinary argument."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


# docs/proposals/019-junctions.md
pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEAD = """type Small = int32 where 0 <= value <= 100
protocol Named:
    fn name(self) -> string
class Base:
    pub t: string
    fn new(self, t: string) -> None:
        self.t = t
    fn name(self) -> string:
        return self.t
class Sub(Base):
    pub extra: int32 = 0
fn show(v: Union[int32, string, list[int32], Base]) -> string:
    return match v:
        n: int32 => `n{n}`
        s: string => s
        l: list[int32] => `{l}`
        b: Base => b.name()
fn opt(v: Option[string]) -> string:
    return v ?? 'none'
fn small() -> Small:
    return Small(5)
"""


def _prints(tmp_path: Path, source: str, expected: str) -> None:
    run_with_asan(tmp_path, HEAD + source, expected)


def test_a_member_of_a_function_call_becomes_a_union(tmp_path: Path) -> None:
    source = """fn main() -> None:
    let n = 1
    print(show(any(n, `a{n}`, [n, 2], Sub(`s{n}`), small())))
    print(show(any(all(`b{n}`, 3), all([n]))))
"""
    _prints(tmp_path, source, "any('n1', 'a1', '[1, 2]', 's1', 'n5')\nany(all('b1', 'n3'), all('[1]'))\n")


def test_a_member_of_a_function_call_becomes_an_option(tmp_path: Path) -> None:
    source = """fn both(v: Option[Union[int64, string]]) -> string:
    return match v:
        None => 'none'
        _ => 'some'
fn main() -> None:
    let n = 1
    print(opt(any(`a{n}`, None)))
    print(both(any(n, `a{n}`, None)))
"""
    _prints(tmp_path, source, "any('a1', 'none')\nany('some', 'some', 'none')\n")


def test_a_member_becomes_a_base_class_or_a_protocol(tmp_path: Path) -> None:
    source = """record Tag:
    t: string
protocol Tagged:
    t: string
fn base(v: Option[Base]) -> string:
    return match v:
        b: Base => b.t
        None => 'none'
fn named(v: Named) -> string:
    return v.name()
fn tagged(v: Tagged) -> string:
    return v.t
fn main() -> None:
    let n = 1
    print(base(any(Sub(`s{n}`), Base(`b{n}`), None)))
    print(named(any(Sub(`s{n}`), Base(`b{n}`))))
    print(tagged(any(Tag { t: `r{n}` }, Base(`b{n}`))))
"""
    _prints(tmp_path, source, "any('s1', 'b1', 'none')\nany('s1', 'b1')\nany('r1', 'b1')\n")


def test_a_member_becomes_a_wider_number_or_the_base_of_a_refined_type(tmp_path: Path) -> None:
    source = """fn wide(a: int64, b: float64, c: Option[complex]) -> string:
    return `{a} {b} {c}`
fn main() -> None:
    let n: int32 = 1
    print(wide(any(n, small()), any(n, 1.5), 2i))
    print(wide(n, 2.5, any(n, 3i)))
"""
    expected = "any('1 1 0+2i', '1 1.5 0+2i', '5 1 0+2i', '5 1.5 0+2i')\nany('1 2.5 1+0i', '1 2.5 0+3i')\n"
    _prints(tmp_path, source, expected)


def test_a_member_of_a_tuple_a_list_or_a_result_converts_inside(tmp_path: Path) -> None:
    source = """fn pair(v: tuple[Named, Union[int32, string]]) -> string:
    let (first, _) = v
    return first.name()
fn many(v: list[Named]) -> string:
    return `{len(v)}`
fn done(v: Result[Union[int32, string], string]) -> string:
    return match v:
        Ok(_) => 'ok'
        Err(e) => e
fn check(n: int32) -> Result[int32, string]:
    return n > 1 ? Err(`e{n}`) : Ok(n)
fn main() -> None:
    let n = 1
    let subs = [Sub(`s{n}`)]
    print(pair(any((Sub(`s{n}`), n), (Sub(`t{n}`), `x{n}`))))
    print(many(any(subs, subs)))
    print(done(any(check(1), check(2))))
"""
    _prints(tmp_path, source, "any('s1', 't1')\nany('1', '1')\nany('ok', 'e2')\n")


def test_a_member_converts_in_methods_and_super(tmp_path: Path) -> None:
    source = """protocol Taker:
    fn take(self, v: Union[int32, string]) -> string
    fn maybe(self, v: Option[string]) -> string
class Plain:
    pub p: string = 'p'
    fn take(self, v: Union[int32, string]) -> string:
        return `{self.p}{show(v)}`
    fn maybe(self, v: Option[string]) -> string:
        return `{self.p}{v ?? 'none'}`
class Loud(Plain):
    pub q: int32 = 1
    fn up(self, n: int32) -> None:
        print(super.take(any(n, `u{n}`)))
        print(super.maybe(any(`u{n}`, None)))
fn main() -> None:
    let n = 1
    print(Plain().take(any(n, `a{n}`)))
    print(any(Plain(), Loud()).maybe(any(`a{n}`, None)))
    let taker: Taker = Loud()
    print(taker.take(any(n, `a{n}`)))
    Loud().up(n)
"""
    expected = (
        "any('pn1', 'pa1')\nany('pa1', 'pnone', 'pa1', 'pnone')\nany('pn1', 'pa1')\n"
        "any('pn1', 'pu1')\nany('pu1', 'pnone')\n"
    )
    _prints(tmp_path, source, expected)


def test_a_member_converts_in_closures_and_junctions_of_callables(tmp_path: Path) -> None:
    source = """fn main() -> None:
    let n = 1
    let prefix = `p{n}`
    let f = lambda v: Union[int32, string] -> string => `{prefix}{show(v)}`
    let g = lambda v: Option[string] -> string => `{prefix}{opt(v)}`
    print(f(any(n, `a{n}`)))
    print(g(any(`a{n}`, None)))
    let both = any(f, f)
    print(both(any(n, `a{n}`)))
"""
    _prints(tmp_path, source, "any('p1n1', 'p1a1')\nany('p1a1', 'p1none')\nany('p1n1', 'p1a1', 'p1n1', 'p1a1')\n")


def test_a_member_converts_in_methods_of_collections(tmp_path: Path) -> None:
    source = """fn main() -> None:
    let n = 1
    let either: list[Union[int32, string]] = [n, `a{n}`]
    let maybe: list[Option[string]] = [`a{n}`, None]
    print(either.contains(any(n, `a{n}`, 'q')))
    print(maybe.contains(any(`a{n}`, None, 'q')))
"""
    _prints(tmp_path, source, "any(true, true, false)\nany(true, true, false)\n")


def test_a_member_converts_inside_functions_with_effects_and_async(tmp_path: Path) -> None:
    source = """effect Ask:
    fn next() -> int32:
        ...
fn work(tag: string) -> string & {Ask}:
    let a = perform Ask.next()
    let r = show(any(a, `{tag}{a}`, [perform Ask.next()]))
    print(r)
    let maybe = opt(any(`{tag}{a}`, None))
    let b = perform Ask.next()
    print(maybe)
    return `{tag}{b}`
async fn later(v: Union[int32, string]) -> string:
    return show(v)
async fn main() -> None:
    let n = 1
    print(show(any(n, `m{n}`)))
    let r = handle work(`t{n}`):
        effect Ask.next():
            let once = resume 3
            return resume 4
    print(r)
    let tasks = later(any(n, `a{n}`))
"""
    runs = "".join(
        f"any('n{a}', 't1{a}', '[{item}]')\n" + f"any('t1{a}', 'none')\n" * 2 for a in (3, 4) for item in (3, 4)
    )
    _prints(tmp_path, source, f"any('n1', 'm1')\n{runs}t14\n")


def test_the_called_function_can_keep_a_converted_member(tmp_path: Path) -> None:
    source = """fn keep(v: Option[Base], kept: list[Option[Base]]) -> Union[Base, string]:
    kept.append(v)
    return match v:
        b: Base => b
        None => 'none'
fn main() -> None:
    let n = 1
    let kept: list[Option[Base]] = []
    print(show(keep(any(Sub(`a{n}`), None), kept)))
    print(len(kept))
"""
    _prints(tmp_path, source, "any('a1', 'none')\n2\n")
