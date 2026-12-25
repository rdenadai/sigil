"""Loops over `tuple[T, ...]` (docs/examples/02-intermediate/08b-collection-iteration-and-control-flow.sl)."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_collections_of_every_element_kind(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record R:
    s: string
class K:
    pub n: int32 = 4
fn make() -> tuple[string, ...]:
    return (`a{1}`, `b{2}`)
fn sum(t: tuple[int32, ...]) -> int32:
    let total = 0
    for x in t:
        if x == 2:
            continue
        if x == 9:
            break
        total += x
    return total
fn first(t: tuple[string, ...]) -> string:
    for i, s in t:
        if i == 1:
            return s
    return ''
fn main() -> None:
    let t: tuple[int32, ...] = (1, 2, 3, 9, 100)
    print(sum(t))
    for s in make():
        print(s)
    print(first(make()))
    for i, s in make():
        print(`{i} {s}`)
    let rs: tuple[R, ...] = (R { s: `r{1}` }, R { s: 'q' })
    for r in rs:
        print(r.s)
    let ks: tuple[K, ...] = (K(), K())
    for k in ks:
        print(k.n)
    let ls: tuple[list[int32], ...] = ([1], [2, 3])
    for l in ls:
        print(l)
    let bs: tuple[bool, ...] = (true, false)
    for b in bs:
        print(b)
    let os: tuple[Option[int32], ...] = (1, None)
    for o in os:
        print(o ?? 0)
    let us: tuple[Union[int32, string], ...] = (1, `u{1}`)
    for u in us:
        print(u is string)
    let ts: tuple[tuple[int32, string], ...] = ((1, `t{1}`), (2, 'z'))
    for x in ts:
        print(x)
    let q: tuple[string, ...] = make()
    for _ in q:
        q := (`n{1}`,)
    print(q)
    print(t)
""",
        "4\na1\nb2\nb2\n0 a1\n1 b2\nr1\nq\n4\n4\n[1]\n[2, 3]\ntrue\nfalse\n1\n0\nfalse\ntrue\n(1, t1)\n(2, z)\n(n1,)\n(1, 2, 3, 9, 100)\n",
    )


def test_a_loop_reads_fields_generics_globals_and_ternaries(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class H:
    pub items: tuple[string, ...]
    fn new(items: tuple[string, ...]):
        self.items = items
    pub fn show(self) -> None:
        for s in self.items:
            for c in s:
                print(c)
fn each_[T](t: tuple[T, ...]) -> int32:
    let n = 0
    for x in t:
        n += 1
    return n
let g: tuple[string, ...] = (`g{0}`, 'h')
fn fin() -> Result[None, string]:
    try:
        return Ok(None)
    finally:
        for s in g:
            print(s)
fn main() -> None:
    H((`k{1}`,)).show()
    let h = H(('m',))
    for s in h.items:
        print(s)
    let ts: tuple[string, ...] = ('a', 'b')
    print(each_(ts))
    print(each_[int32]((1, 2, 3)))
    let _ = fin()
    for x in (true ? ts : g):
        print(x)
""",
        "k\n1\nm\n2\n3\ng0\nh\na\nb\n",
    )


def test_a_generator_and_an_async_function_loop_over_a_tuple(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """import std.files.io as io
import std.chrono.time as time
from std.files.io import IoError
fn gen(t: tuple[string, ...]) -> Iterator[string]:
    for i, s in t:
        yield `{i}{s}`
    for s in t:
        yield s
fn all_(t: tuple[string, ...]) -> Iterator[string]:
    yield from t
fn use() -> Result[None, PipelineError]:
    let t: tuple[string, ...] = (`x{1}`, 'y')
    for s in gen(t):
        print(s)
    for s in gen(t):
        print(s)
        break
    for s in all_(t):
        print(s)
    return Ok(None)
async fn main() -> Result[None, IoError]:
    let _ = use()
    let t: tuple[string, ...] = (`p{1}`, 'q')
    for s in t:
        await time.sleep(time.milliseconds(1))
        print(s)
    return Ok(None)
""",
        "0x1\n1y\nx1\ny\n0x1\nx1\ny\np1\nq\n",
    )


def test_the_body_may_perform_and_resume_more_than_once(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Log:
    fn put(s: string) -> int32:
        ...
fn run(t: tuple[string, ...]) -> int32 & {Log}:
    let total = 0
    for s in t:
        total += perform Log.put(s)
    for i, s in t:
        total += perform Log.put(`{i}{s}`)
    return total
fn ints(t: tuple[int32, ...]) -> int32 & {Log}:
    let total = 0
    for n in t:
        let k = perform Log.put(`{n}`)
        total += k * n
    return total
fn mk() -> tuple[string, ...]:
    return (`a{1}`, 'b')
fn temp() -> int32 & {Log}:
    let total = 0
    for s in mk():
        total += perform Log.put(s)
    return total
fn main() -> None:
    let t: tuple[string, ...] = mk()
    let r = handle run(t):
        effect Log.put(s):
            print(s)
            return resume 2
    print(r)
    let q: tuple[int32, ...] = (1, 2)
    let w = handle ints(q):
        effect Log.put(s):
            let a = resume 1
            let b = resume 2
            return a + b
    print(w)
    let z = handle temp():
        effect Log.put(s) => resume 3
    print(z)
""",
        "a1\nb\n0a1\n1b\n8\n18\n6\n",
    )


def test_a_handler_clause_resumes_from_a_tuple_loop(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Pick:
    fn get() -> int32:
        ...
fn base() -> int32 & {Pick}:
    return perform Pick.get()
fn main() -> None:
    let t: tuple[int32, ...] = (3, 5, 4)
    let ss: tuple[string, ...] = (`s{1}`, 't')
    let r = handle base():
        effect Pick.get():
            for s in ss:
                print(s)
            let best = 0
            for n in t:
                let v = resume n
                if v > best:
                    best := v
            return best
    print(r)
""",
        "s1\nt\n5\n",
    )
