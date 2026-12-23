"""Generic local functions (docs/examples/01-basics/07c-local-functions-captures-and-generics.sl)."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

BOX = """class Box[T]:
    pub value: T
    fn new(value: T):
        self.value = value
"""
ASK = """effect Ask:
    fn ask() -> int32:
        ...
"""


def test_a_generic_local_function_recurses(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let tag = `t{1}`
    fn last[T](value: T, n: int32) -> T:
        print(tag)
        if n == 0:
            return value
        return last(value, n - 1)
    fn swap[A, B](a: A, b: B, n: int32) -> int32:
        if n == 0:
            return 0
        print(a)
        return swap(b, a, n - 1) + 1
    print(last(`s{1}`, 1))
    print(last(7, 0))
    print(swap(1, `x{2}`, 3))
""",
        "t1\nt1\ns1\nt1\n7\n1\nx2\n1\n3\n",
    )


def test_a_local_function_belongs_to_each_specialization_of_the_function_around_it(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        BOX
        + """    pub fn go(self, tag: string) -> list[string]:
        let head = `<{tag}>`
        fn show[U](u: U, extra: T) -> string:
            print(u)
            print(extra)
            return head
        return [show(1, self.value), show('x', self.value)]
class Sub(Box[string]):
    fn new():
        super(`sub{1}`)
fn outer[T](v: T) -> T:
    fn inner[U](u: U) -> list[U]:
        return [u, u]
    print(inner(v))
    print(inner([v]))
    return v
fn main() -> None:
    print(Box[int32](7).go('a'))
    print(Sub().go('c'))
    print(outer(`o{1}`))
    print(outer(2))
""",
        "1\n7\nx\n7\n[<a>, <a>]\n1\nsub1\nx\nsub1\n[<c>, <c>]\n[o1, o1]\n[[o1], [o1]]\no1\n[2, 2]\n[[2], [2]]\n2\n",
    )


def test_an_inner_function_captures_generic_local_functions(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let base = `b{1}`
    fn outer[A](a: A, n: int32) -> string:
        fn inner[B](b: B) -> string:
            print(b)
            if n == 0:
                return base
            return outer[B](b, n - 1)
        return inner[A](a)
    print(outer(`m{5}`, 1))
    let calls: list[Callable[int32, string]] = []
    for i in range(0, 2):
        let text = `i{i}`
        fn read[T](v: T) -> string:
            print(v)
            return text
        calls.append(lambda x: int32 => read(x))
        calls.append(read[int32])
    for call in calls:
        print(call(9))
""",
        "m5\nm5\nb1\n9\ni0\n9\ni0\n9\ni1\n9\ni1\n",
    )


def test_a_function_inside_a_local_function_calls_it(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn main() -> None:
    let text = `t{1}`
    fn down(n: int32) -> Callable[int32, int32]:
        fn step(m: int32) -> int32:
            print(text)
            if m == 0:
                return 0
            let next = down(m - 1)
            return next(m - 1)
        return step
    let first = down(2)
    print(first(2))
""",
        "t1\nt1\nt1\n0\n",
    )


def test_a_generic_local_function_is_a_value_in_a_generic_function(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn apply[X](f: Callable[X, X], v: X) -> X:
    return f(v)
fn deco[A, R](f: Callable[A, R]) -> Callable[A, R]:
    print('deco')
    return f
fn run[Q](q: Q) -> Q:
    let keep = [q]
    fn id[T](v: T) -> T:
        print(len(keep))
        return v
    @deco
    fn same[V](v: V) -> V:
        return v
    let g: Callable[Q, Q] = id[Q]
    return same[Q](apply[Q](g, apply[Q](id[Q], q)))
fn main() -> None:
    print(run(`z{1}`))
    print(run(3))
""",
        "deco\n1\n1\nz1\ndeco\n1\n1\n3\n",
    )


def test_a_generic_local_function_builds_classes_and_records_of_its_parameter(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        BOX
        + """record Pair[K]:
    k: K
fn count[X](xs: list[X]) -> int64:
    return len(xs)
fn main() -> None:
    fn wrap[T](v: T, n: int32) -> Box[T]:
        let p: Pair[T] = Pair { k: v }
        print(count([v]) + count[list[T]]([[v]]))
        if n == 0:
            return Box[T](p.k)
        let b: Box[T] = wrap[T](v, n - 1)
        return Box[T](b.value)
    print(wrap(`q{1}`, 1).value)
    print(wrap([1], 0).value)
""",
        "2\n2\nq1\n2\n[1]\n",
    )


def test_a_hidden_type_parameter_stays_a_type_of_its_own(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        BOX
        + """    pub fn go[U](self, u: U) -> U:
        let own = self.value
        fn inner[T](v: T, n: int32) -> T:
            print(own)
            fn deep(w: T) -> list[T]:
                let l: list[T] = [w]
                return l
            print(deep(v))
            if n > 0:
                return inner[T](v, n - 1)
            return v
        return inner[U](u, 1)
fn main() -> None:
    print(Box[int32](1).go[string](`a{1}`))
""",
        "1\n[a1]\n1\n[a1]\na1\n",
    )


def test_a_local_function_uses_the_bound_of_the_function_around_it(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Named:
    fn name(self) -> string:
        ...
protocol Holds[V]:
    fn get(self) -> V:
        ...
class Sensor:
    pub fn name(self) -> string:
        return `roof{1}`
    pub fn get(self) -> int32:
        return 4
class Holder[T: Named]:
    pub value: T
    fn new(value: T):
        self.value = value
    pub fn go[U: Named](self, u: U) -> string:
        fn inner[W: Named](w: W) -> string:
            fn deep() -> string:
                return `{u.name()}{w.name()}`
            return deep()
        return inner(self.value)
fn outer[T: Holds[int32]](v: T) -> int32:
    fn inner[U](u: U) -> int32:
        return v.get() + 1
    return inner('a')
fn main() -> None:
    print(Holder[Sensor](Sensor()).go(Sensor()))
    print(outer(Sensor()))
""",
        "roof1roof1\n5\n",
    )


def test_async_and_generator_functions_hold_generic_local_functions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """async fn work[T](v: T) -> T:
    let k = `k{1}`
    fn id[U](u: U) -> U:
        print(k)
        return u
    async fn later[W](w: W, n: int32) -> W:
        if n == 0:
            return id[W](w)
        return await later[W](w, n - 1)
    return await later[T](v, 2)
fn twice[T](v: T) -> Iterator[T]:
    let k = `g{1}`
    fn show[U](u: U) -> U:
        print(k)
        return u
    yield show[T](v)
async fn main() -> Result[None, PipelineError]:
    print(await work(`w{2}`))
    print(await work(4))
    for x in twice(`y{1}`):
        print(x)
    return Ok(None)
""",
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "k1\nw2\nk1\n4\ng1\ny1\n"


def test_handlers_and_effectful_cleanup_use_generic_local_functions(tmp_path: Path) -> None:
    # The original frame runs its `finally` as well as the resumed copy.
    run_with_asan(
        tmp_path,
        ASK
        + """fn body[T](v: T) -> int32 & {Ask}:
    let k = `k{1}`
    try:
        return perform Ask.ask()
    finally:
        fn show[U](u: U) -> None:
            print(u)
            print(k)
        show(v)
fn run(q: string) -> int32:
    let k = `r{1}`
    fn id[T](v: T) -> T:
        print(k)
        return v
    let r: int32 = handle body(id(q)):
        effect Ask.ask() => resume id(5)
    return id(r)
fn main() -> None:
    print(run(`t{1}`))
""",
        "r1\nr1\nt1\nk1\nt1\nk1\nr1\n5\n",
    )


def test_closures_of_an_effectful_cleanup_are_released_once(tmp_path: Path) -> None:
    # The leak check of the sanitizer covers a missing release.
    run_with_asan(
        tmp_path,
        ASK
        + """fn body[T](v: T, flag: bool) -> int32 & {Ask}:
    let k = `k{1}`
    try:
        let n = perform Ask.ask()
        return n
    finally:
        fn show[U](u: U) -> None:
            print(u)
            print(k)
        fn plain() -> None:
            show([v])
        show(v)
        show(1)
        plain()
        if flag:
            let k = `inner{1}`
            fn show[U](u: U) -> None:
                print(k)
            show('x')
            let f: Callable[int32, None] = show[int32]
            f(2)
fn main() -> None:
    let r: int32 = handle body(`t{3}`, true):
        effect Ask.ask() => resume 5
    print(r)
""",
        2 * "t3\nk1\n1\nk1\n[t3]\nk1\ninner1\ninner1\n" + "5\n",
    )


def test_a_generic_function_handles_a_generic_function(tmp_path: Path) -> None:
    # Coverage program: docs/examples/03-advanced/20-effects.sl.
    run_with_asan(
        tmp_path,
        ASK
        + """fn inner[A](a: A) -> int32 & {Ask}:
    let n = perform Ask.ask()
    let l: list[A] = [a]
    print(l)
    return n
fn body[T](v: T) -> int32 & {Ask}:
    let k = `k{1}`
    try:
        let n = inner(v)
        return n
    finally:
        fn show[U](u: U) -> None:
            print(u)
            print(k)
        let w: T = v
        show(w)
fn run[T](q: T) -> T:
    let r: int32 = handle body([q]):
        effect Ask.ask() => resume 5
    print(r)
    return q
fn main() -> None:
    print(run(`s{1}`))
    print(run(3))
""",
        "[[s1]]\n[s1]\nk1\n[s1]\nk1\n5\ns1\n[[3]]\n[3]\nk1\n[3]\nk1\n5\n3\n",
    )
