"""Effect operations whose values are unions with record, tuple, option or class members."""

import re
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

POINT = """record Point:
    x: int32
    name: string
"""

COUNTER = """class Counter:
    count: int32

    fn new(count: int32):
        self.count = count

let shared: Counter = Counter(5)
"""

# Each kind maps `make(n)` to the aggregate member for n > 0 and to another member otherwise.
KINDS = {
    "record": (
        "Union[int32, Point]",
        POINT,
        "    if n > 0:\n        return Point { x: n, name: `p{n}` }\n    return n\n",
    ),
    "tuple": (
        "Union[string, tuple[int32, string]]",
        "",
        "    if n > 0:\n        return (n, `t{n}`)\n    return `s{n}`\n",
    ),
    "option": (
        "Union[int32, Option[Point]]",
        POINT,
        "    if n > 0:\n        return Point { x: n, name: `p{n}` }\n    if n == 0:\n        return None\n    return n\n",
    ),
    "class": (
        "Union[int32, Counter]",
        COUNTER,
        "    if n > 0:\n        return shared\n    return n\n",
    ),
}

# Member values equal to `make(seed)` and `make(-seed)`, written without the union-typed helper.
MEMBERS = {
    "record": ("Point { x: seed, name: `p{seed}` }", "-seed"),
    "tuple": ("(seed, `t{seed}`)", "`s-{seed}`"),
    "option": ("Point { x: seed, name: `p{seed}` }", "-seed"),
    "class": ("shared", "-seed"),
}

COMPUTATION = """    let first: U = perform Choice.pick(1)
    let seen: int32 = perform Choice.check(first)
    let second: U = perform Choice.pick(seen + 1)
    return second
"""

CHECK = """        effect Choice.check(value):
            if value == make(1):
                return resume 2
            return resume 0
"""


def _program(kind: str, main: str, computation: str = COMPUTATION, prelude: str = "") -> str:
    """Build a program where `U` stands for the kind's union and `make(n)` builds one of its values."""
    union, declarations, make = KINDS[kind]
    source = f"""effect Choice:
    fn pick(seed: int32) -> U:
        ...
    fn check(value: U) -> int32:
        ...

{declarations}
fn make(n: int32) -> (U):
{make}
fn choose() -> (U) & {{Choice}}:
{computation}
{prelude}fn main() -> None:
{main}"""
    return re.sub(r"\bU\b", union, source)


KIND_NAMES = sorted(KINDS)


@pytest.mark.parametrize("kind", KIND_NAMES)
def test_union_values_perform_resume_and_return(tmp_path: Path, kind: str) -> None:
    # docs/examples/04-expert/20-effects.sl: each resume of a multi-shot clause gets its own union value.
    main = (
        """    let result: U = handle choose():
        effect Choice.pick(seed):
            let a: U = resume make(seed)
            let b: U = resume make(-1)
            print(b == make(1))
            return a
"""
        + CHECK
        + "    print(result == make(3))\n"
    )
    run_with_asan(tmp_path, _program(kind, main), "false\nfalse\ntrue\ntrue\n")


@pytest.mark.parametrize("kind", KIND_NAMES)
def test_union_clause_locals_survive_resumes(tmp_path: Path, kind: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a clause local keeps its value across every resume.
    main = (
        """    let result: U = handle choose():
        effect Choice.pick(seed):
            let kept: U = make(seed)
            let other: U = make(-seed)
            let a: U = resume kept
            other := a
            print(kept == make(seed))
            return other
"""
        + CHECK
        + "    print(result == make(3))\n"
    )
    run_with_asan(tmp_path, _program(kind, main), "true\ntrue\ntrue\n")


@pytest.mark.parametrize("kind", KIND_NAMES)
def test_union_abort_and_finally(tmp_path: Path, kind: str) -> None:
    # docs/examples/04-expert/20-effects.sl: an abort discards the original frame and its resumed clone,
    # and each runs its `finally` once.
    computation = """    try:
        let first: U = perform Choice.pick(1)
        let seen: int32 = perform Choice.check(first)
        return make(seen)
    finally:
        print('cleanup')
"""
    main = """    let result: U = handle choose():
        effect Choice.pick(seed):
            let kept: U = make(seed)
            return resume kept
        effect Choice.check(value):
            print(value == make(1))
            abort make(7)
    print(result == make(7))
    print(result == make(-7))
"""
    run_with_asan(tmp_path, _program(kind, main, computation), "true\ncleanup\ncleanup\ntrue\nfalse\n")


@pytest.mark.parametrize("kind", KIND_NAMES)
def test_union_values_in_loops(tmp_path: Path, kind: str) -> None:
    # docs/examples/04-expert/20-effects.sl: loops in the computation and in the clause carry union values.
    computation = """    let items: list[U] = [make(1), make(-2), make(3)]
    let total: int32 = 0
    for item in items:
        total := total + perform Choice.check(item)
    let last: U = perform Choice.pick(total)
    return last
"""
    main = (
        """    let result: U = handle choose():
        effect Choice.pick(seed):
            let best: U = make(-1)
            for k in 1..3:
                let value: U = resume make(seed + k)
                if value == make(3):
                    best := value
            return best
"""
        + CHECK
        + "    print(result == make(3))\n"
    )
    run_with_asan(tmp_path, _program(kind, main, computation), "true\n")


@pytest.mark.parametrize("kind", KIND_NAMES)
def test_union_branch_bindings_resume_members(tmp_path: Path, kind: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a branch binds a member value to a union local and resumes it,
    # and the other path resumes a member value directly.
    aggregate, other = MEMBERS[kind]
    main = (
        f"""    let result: U = handle choose():
        effect Choice.pick(seed):
            if seed == 1:
                let value: U = {aggregate}
                return resume value
            return resume {other}
"""
        + CHECK
        + "    print(result == make(-3))\n"
    )
    run_with_asan(tmp_path, _program(kind, main), "true\n")


@pytest.mark.parametrize("kind", KIND_NAMES)
def test_union_forwarding_clause_loop_branch_and_abort(tmp_path: Path, kind: str) -> None:
    # docs/examples/04-expert/20-effects.sl: unions cross a nested effectful call, a clause loop that resumes
    # in a branch, and an abort from a branch.
    computation = """    let a: U = perform Choice.pick(1)
    if a == make(2):
        let again: U = perform Choice.pick(5)
        return again
    return a
"""
    prelude = """fn middle() -> (U) & {Choice}:
    let got: U = choose()
    let other: U = perform Choice.pick(9)
    if got == other:
        return make(-1)
    return got

"""
    main = (
        """    let looped: U = handle middle():
        effect Choice.pick(seed):
            let best: U = make(0)
            let k: int32 = 0
            loop k < 3:
                if k == 1:
                    let value: U = resume make(seed + k)
                    best := value
                k := k + 1
            return best
"""
        + CHECK
        + """    print(looped == make(6))
    let aborted: U = handle middle():
        effect Choice.pick(seed):
            if seed == 9:
                abort make(99)
            return resume make(seed)
"""
        + CHECK
        + "    print(aborted == make(99))\n"
    )
    # Every class member is the one shared instance, so `got == other` holds and `middle` returns `make(-1)`.
    expected = "false\ntrue\n" if kind == "class" else "true\ntrue\n"
    run_with_asan(tmp_path, _program(kind, main, computation, prelude), expected)


def test_union_members_mix_in_operations(tmp_path: Path) -> None:
    # docs/examples/03-advanced/15e-union-members.sl: every inline member kind and a class handle in one union,
    # a generic record member, an optional union, and a union inside a tuple argument.
    run_with_asan(
        tmp_path,
        POINT
        + """
record Wrap[T]:
    value: T
    tag: string

class Counter:
    count: int32

    fn new(count: int32):
        self.count = count

record Holder:
    at: Union[int32, Point]

effect Ask:
    fn many(n: int32) -> Union[Point, tuple[int32, string], Option[string], Counter, int32]:
        ...
    fn wrap(n: int32) -> Union[int32, Wrap[string]]:
        ...
    fn nested(n: int32) -> Option[Union[int32, Point]]:
        ...
    fn pair(value: tuple[Union[string, Point], int32]) -> int32:
        ...

fn work() -> (Union[int32, Point]) & {Ask}:
    let a = perform Ask.many(1)
    let b = perform Ask.many(2)
    let c = perform Ask.many(3)
    let d = perform Ask.many(4)
    let w = perform Ask.wrap(1)
    let o = perform Ask.nested(2)
    let p: Union[string, Point] = Point { x: 3, name: `n` }
    let total = perform Ask.pair((p, 4))
    let h = Holder { at: Point { x: total, name: `h` } }
    let ew: Union[int32, Wrap[string]] = Wrap[string] { value: 'w1', tag: 'g' }
    let eo: Option[Union[int32, Point]] = Point { x: 2, name: 'o' }
    let eh: Union[int32, Point] = Point { x: 40, name: 'h' }
    print(a != d)
    print(w == ew)
    print(o == eo)
    print(h.at == eh)
    print(b != c)
    return h.at

fn main() -> None:
    let counter = Counter(4)
    let r = handle work():
        effect Ask.many(n):
            if n == 1:
                return resume Point { x: n, name: `p` }
            if n == 2:
                return resume (n, `t`)
            if n == 3:
                return resume `s`
            return resume counter
        effect Ask.wrap(n) => resume Wrap[string] { value: `w{n}`, tag: `g` }
        effect Ask.nested(n) => resume Point { x: n, name: `o` }
        effect Ask.pair(value):
            let (left, right) = value
            let expected: Union[string, Point] = Point { x: 3, name: 'n' }
            print(left == expected)
            return resume right * 10
    let er: Union[int32, Point] = Point { x: 40, name: 'h' }
    print(r == er)
    print(counter.count)
""",
        "true\ntrue\ntrue\ntrue\ntrue\ntrue\ntrue\n4\n",
    )
