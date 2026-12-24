"""Junctions whose parts suspend. The body with `perform` prints what the body with ordinary calls prints."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20f-effect-places.sl: an expression with effects may stand wherever one without may.

PRELUDE = """effect Num:
    fn num(k: int32) -> int32:
        ...
class T:
    pub n: int32
    fn new(n: int32):
        self.n = n
    fn add(self, k: int32, by: int32 = 10) -> int32:
        return self.n + k * by
    fn late(self, k: int32, by: int32 = NUM(7)) -> int32:
        return self.n + k * by
let g: any[int32] = any(1, 2, 5)
let gt: any[T] = any(T(1), T(2))
let gf: any[Callable[int32, int32]] = any(lambda x: int32 => x + 1)
fn num(k: int32) -> int32:
    print(k)
    return k + 1
fn two(a: int32, b: int32) -> int32:
    return a * 10 + b
fn late(a: int32, b: int32 = NUM(9)) -> int32:
    return a * 10 + b
fn take(j: any[int32]) -> string:
    return `{j}`
fn replace(k: int32) -> int32EFFECTS:
    g := any(NUM(70), 80)
    gt := any(T(70 + k), T(80))
    gf := any(lambda x: int32 => x * 2)
    return k
fn made() -> any[T]EFFECTS:
    return any(T(NUM(1)), T(5))
fn returned(k: int32) -> any[int32]EFFECTS:
    if k == 0:
        return any(NUM(1), 2)[NUM(0) - 1]
    return any(1, 2) + NUM(k)
fn body() -> NoneEFFECTS:
    let j: any[int32] = any(1, 2, 5)
    let a: all[int32] = all(1, 2)
    let t: any[T] = any(T(1), T(2))
    let i: int32 = 0
BODY
fn main() -> None:
    RUN
"""
HANDLED = """handle body():
        effect Num.num(k) => resume num(k)"""

BODIES = {
    "literals and indexes": """
print(any(NUM(1), 2, NUM(3)))
print(all(1, all(NUM(2), 3)))
let v: any[int32] = any(NUM(4), 5)
v := any(NUM(6))
print(v)
print(j[NUM(0)])
print(any(NUM(1), 2)[NUM(0)])
print(take(any(NUM(1), 2)))
print(returned(0))
print(returned(3))
print(`{any(NUM(1), 2)}`)
""",
    "operators": """
print(j + NUM(1) * j - NUM(2))
print(NUM(1) + j)
print(-any(NUM(1), 2))
print(j > NUM(1))
print(any(NUM(1), 2) == all(NUM(1), 2))
print(not (j > NUM(1)))
print((j > NUM(1)) and (a > NUM(2)))
print((NUM(0) == 9) and (j > NUM(1)))
print((NUM(0) == 9) or (NUM(1) == 2 ? j > 1 : j > 2))
let b: bool = j > NUM(1)
print(b)
""",
    "conditions": """
if j > NUM(1):
    print(j)
    NUM(8)
    print(j)
    j := any(NUM(7), 9)
    print(j)
else:
    print(j)
print(j)
if g > 1:
    g := any(NUM(3))
    print(g)
else:
    print(g)
    NUM(8)
    print(g)
print(g)
if j > NUM(70):
    print('a')
else if a > NUM(0):
    print(a)
if a != 2:
    print(a)
else:
    a := all(4)
    print(a)
print(j > NUM(1) ? NUM(2) : NUM(3))
print(match i:
    0 if j > NUM(60) => 'x'
    n if a > NUM(n) => 'y'
    _ => 'z')
loop j > NUM(i):
    i := i + 3
    if i == 6:
        break
loop a > i - 6:
    i := i + 1
    NUM(i)
assert a > NUM(-2)
""",
    "loops": """
for x in any(NUM(1), 2, 5):
    if x == 2:
        continue
    print(x + NUM(1))
    x := any(NUM(9))
    print(x)
for x in j:
    j := any(NUM(1))
    for y in any(NUM(1), 2):
        print(x + y)
        if y == 2:
            break
print(j)
for _ in t:
    NUM(5)
let empty: any[int32] = any()
for x in empty:
    NUM(5)
""",
    "calls": """
print(two(any(NUM(1), 2), NUM(3)))
print(two(b=any(NUM(1), 2), a=j))
print(t.add(NUM(1)))
print(t.add(by=NUM(1), k=any(NUM(2), 3)))
print(t.late(1))
print(T(NUM(1)).late(any(NUM(2), 3)))
print(late(any(1, 2)))
print(late(any(NUM(1), 2)))
print(t.add(i == 0 ? NUM(1) : 3))
print(t.add(by=2, k=(match i:
    n if n > 3 => NUM(n)
    _ => 5)))
print(made().add(NUM(2)))
print(t[NUM(0)].add(NUM(1)))
print(gt.add(replace(3)))
print(gt[0].add(replace(4)))
print(g + replace(NUM(1)))
print(g > replace(0))
""",
    "callables": """
let f: any[Callable[int32, int32]] = any(num, lambda x: int32 => x + i)
print(f(NUM(4)))
print(f[1](NUM(4)))
print(f[NUM(0) - 1](5))
print(f(any(NUM(4), 6)))
print(gf(replace(3)))
gf := any(num)
print(gf[0](replace(3)))
let k: int32 = NUM(0) - 1
NUM(8)
print(f[k](3))
""",
    "writes": """
t.n := NUM(4)
print(t.n)
t.n += NUM(4)
print(t.n)
t[NUM(0)].n := 9
print(t.n)
t[NUM(0) - 1].n += NUM(3)
print(t.n)
made().n := NUM(1)
gt.n := replace(3)
print(gt.n)
gt.n += replace(5)
print(gt.n)
for x in t:
    x.n := NUM(6)
    print(x.add(NUM(1)))
print(t.n)
""",
}


@pytest.mark.parametrize("name", BODIES)
def test_a_junction_with_parts_that_suspend_prints_what_ordinary_code_prints(tmp_path: Path, name: str) -> None:
    lines = "\n".join(f"    {line}" for line in BODIES[name].strip().split("\n"))
    source = PRELUDE.replace("BODY", lines)
    ordinary = source.replace("EFFECTS", "").replace("NUM(", "num(").replace("RUN", "body()")
    performing = source.replace("EFFECTS", " & {Num}").replace("NUM(", "perform Num.num(").replace("RUN", HANDLED)
    printed = run_program(tmp_path, ordinary, capture_native_output=True)
    assert printed.returncode == 0, printed.stderr
    assert printed.stdout
    directory = tmp_path / "performing"
    directory.mkdir()
    run_with_asan(directory, performing, printed.stdout)


def test_clauses_give_junctions_and_take_them(tmp_path: Path) -> None:
    source = """effect Pick:
    fn pick(k: int32) -> any[int32]:
        ...
effect Num:
    fn num(k: int32) -> int32:
        ...
class Base:
    pub n: int32
    fn new(n: int32):
        self.n = n
    fn values(self, k: int32) -> any[int32] & {Pick, Num}:
        let j: any[int32] = perform Pick.pick(self.n)
        if j > perform Num.num(k):
            print(j)
            return any(perform Num.num(j[0] == 1 ? 1 : 2), 8)
        return j + 1
class Derived(Base):
    pub m: int32 = 4
    fn every(self) -> all[int32] & {Pick, Num}:
        for v in self.values(1):
            print(v)
        return all(perform Num.num(self.m), self.n)
fn run[T](v: T) -> string & {Pick, Num}:
    let d: Derived = Derived(3)
    let a: all[int32] = d.every()
    return `{a} {v}`
fn sum() -> any[int32] & {Num}:
    return any(1, 2) + perform Num.num(1)
fn main() -> None:
    print(handle run('x'):
        effect Pick.pick(k) => resume any(k, 1)
        effect Num.num(k) => resume k * 2)
    print(handle run(5):
        effect Pick.pick(k):
            let s: string = resume any(k, 7)
            return `<{s}>`
        effect Num.num(k) => resume k)
    print(handle sum():
        effect Num.num(k):
            let a: any[int32] = resume k
            let b: any[int32] = resume k + 10
            print(a)
            return b)
"""
    expected = "any(3)\nany(4)\nany(8)\nall(8, 3) x\nany(3, 7)\nany(2)\nany(8)\n<all(4, 3) 5>\nany(2, 3)\nany(12, 13)\n"
    run_with_asan(tmp_path, source, expected)
