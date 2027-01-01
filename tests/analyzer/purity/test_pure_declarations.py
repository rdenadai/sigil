"""Which functions can be `pure`, for docs/examples/04-expert/29-pure-functions.sl."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from src.analyzer.purity.program import PurityAnalysis
from tests.analyzer.purity import programs


@pytest.fixture
def analyze_program(tmp_path: Path) -> Callable[..., dict[str, Any]]:
    return partial(programs.analyze, tmp_path)


@pytest.fixture
def purity_errors(tmp_path: Path) -> Callable[..., list[tuple[str | None, int | None, str]]]:
    return partial(programs.errors, tmp_path)


def test_pure_scalar_constant_read_does_not_solve_the_whole_program(
    purity_errors: Callable[..., list[tuple[str | None, int | None, str]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(_: PurityAnalysis) -> None:
        pytest.fail("a read of a scalar constant triggered whole-program analysis")

    monkeypatch.setattr(PurityAnalysis, "solve_everything", forbidden)
    assert purity_errors("const TOP: int32 = 10\npure fn top() -> int32:\n    return TOP\n") == []


DECLARATIONS = """extern 'C' fn abs(x: int32) -> int32 & {}
extern 'C' fn rand() -> int32
record Pt:
    x: int32
    tags: list[int32] = [1]
class Ctor:
    pub v: int32
    pure fn new(v: int32):
        self.v = v
class Ctor2:
    pub v: int32
    fn new(v: int32):
        print('made')
        self.v = v
class Init:
    pub v: int32 = noisy(1)
literal nn: int32 = noisy($value)
literal kk: int32 = $value * 1000
effect Ask:
    fn ask() -> int32:
        ...
    fn list_of() -> list[int32]:
        ...
class K:
    static total: int32 = 0
    static items: list[int32] = []
    pub n: int32 = 0
    pub xs: list[int32] = []
    pub static pure fn make(n: int32) -> K:
        let k = K()
        k.n := n
        return k
    static fn bump() -> None:
        K.total += 1
    pure fn new_n(self, n: int32) -> K:
        let k = K()
        k.n := n + self.n
        return k
    fn chain(self) -> K:
        return self
fn noisy(x: int32) -> int32:
    print(x)
    return x
fn asks() -> int32 & {Ask}:
    return perform Ask.ask() + 1
fn lists() -> int32 & {Ask}:
    let xs = perform Ask.list_of()
    xs.append(1)
    return 1
fn bad_push(xs: list[int32]) -> int64:
    xs.append(1)
    return 1
class Quiet:
    pub v: int32 = 0
    fn me(self) -> Quiet:
        return self
class Loud(Quiet):
    override fn me(self) -> Quiet:
        print('loud')
        return self
let count = 0
let names: list[string] = ['a']
const TOP = 10
let limit = 3
fn bump() -> None:
    count += 1
    names.append('b')
fn deep(x: int32) -> int32:
    return noisy(x)
"""

PURE = """pure fn ok_c(x: int32) -> int32:
    unsafe:
        return abs(x)
pure fn ok_h() -> int32:
    return handle asks():
        effect Ask.ask() => resume 41
        effect Ask.list_of() => resume [1]
pure fn ok_gen(n: int32) -> Iterator[int32]:
    let i = 0
    loop i < n:
        yield i
        i++
pure async fn ok_async(x: int32) -> int32:
    return x + 1
pure async fn ok_async2(x: int32) -> int32:
    let t = spawn(ok_async(x))
    return await t
pure fn ok_rec(x: int32) -> int32:
    let p = Pt { x: x }
    assert p.x == x
    return p.x + 5kk
pure fn ok_ctor(x: int32) -> int32:
    let c = Ctor(x)
    return c.v + K.make(3).new_n(4).n
pure fn ok_match(o: Option[list[int32]]) -> int64:
    return match o:
        None => 0
        xs: list[int32] => xs.len()
pure fn ok_junc(x: int32) -> bool:
    let j = any(1, 2, x)
    return j == 3
pure fn even(n: int32) -> bool:
    return n == 0 ? true : odd(n - 1)
fn odd(n: int32) -> bool:
    return n == 0 ? false : even(n - 1)
pure fn ok_local(xs: list[int32]) -> int32:
    pure fn inner(v: int32) -> int32:
        return v * 2
    let f = lambda v: int32 -> int32 & {} => inner(v)
    return f(3)
pure fn ok_swap(xs: list[int32]) -> list[int32]:
    let a: list[int32] = []
    let b: list[int32] = [2]
    (a, b) := (b, a)
    a.append(1)
    return a
pure fn ok_tuple(xs: list[int32]) -> int64:
    let (a, n) = (xs, 2)
    let (b, _) = ([1], xs)
    b.append(n)
    return a.len()
pure fn ok_fallthrough(xs: list[int32]) -> list[int32]:
    let out = [...xs]
    out.append(1)
    out.sort()
    return out
pure fn ok_globals() -> int32:
    return limit + TOP
pure fn ok_reassigned(xs: list[int32]) -> list[int32]:
    xs := []
    xs.append(3)
    return xs
pure fn ok_stages(xs: list[int32]) -> int32:
    let s = xs |> transform(lambda x => x * 2) |> reduce(0, lambda a, b => a + b)
    return match s:
        Ok(v) => v
        Err(_) => 0
pure fn ok_closure(n: int32) -> int64:
    let calls: list[int32] = []
    fn note(v: int32) -> None:
        calls.append(v)
    note(n)
    return calls.len()
pure fn ok_holder(k: K) -> int32:
    let mine: list[K] = [k]
    mine.append(K())
    let copy = K.make(k.n)
    copy.xs.append(1)
    copy.n += 1
    return copy.n
"""


def test_functions_with_no_effect_outside_of_themselves_are_pure(purity_errors) -> None:
    assert purity_errors(DECLARATIONS + PURE) == []


@pytest.mark.parametrize(
    ("source", "code", "message"),
    [
        pytest.param(
            "pure fn f() -> int32:\n    print('x')\n    return 1",
            "E0390",
            "'f' is declared pure but prints",
            id="direct_print",
        ),
        pytest.param(
            "fn f() -> int32 & {}:\n    print('x')\n    return 1",
            "E0390",
            "'f' is declared pure but prints",
            id="empty_clause",
        ),
        pytest.param(
            "pure fn f(x: int32) -> int32:\n    return deep(x)",
            "E0390",
            "'f' is declared pure but calls 'deep', which prints",
            id="indirect_print",
        ),
        pytest.param(
            "pure fn f() -> string:\n    return input()",
            "E0390",
            "'f' is declared pure but calls 'input', which reads the keyboard",
            id="input",
        ),
        pytest.param(
            "pure fn f() -> int32:\n    count := 4\n    return 1",
            "E0390",
            "'f' is declared pure but assigns the module variable 'count'",
            id="global_assignment",
        ),
        pytest.param(
            "pure fn f() -> int32:\n    let known = names\n    known.append('c')\n    return 1",
            "E0390",
            "'f' is declared pure but changes the module variable 'names'",
            id="global_mutation",
        ),
        pytest.param(
            "pure fn f() -> int32:\n    bump()\n    return 1",
            "E0390",
            "'f' is declared pure but calls 'bump', which assigns the module variable 'count'",
            id="indirect_global",
        ),
        pytest.param(
            "pure fn f() -> int32:\n    return count",
            "E0392",
            "'f' is declared pure but reads the module variable 'count', which can change",
            id="global_read",
        ),
        pytest.param(
            "pure fn f() -> int32:\n    K.bump()\n    return 1",
            "E0390",
            "'f' is declared pure but calls 'K.bump', which assigns the static field 'K.total'",
            id="static_field",
        ),
        pytest.param(
            "pure fn f() -> int32:\n    K.items.append(3)\n    return 1",
            "E0390",
            "'f' is declared pure but changes the static field 'K.items'",
            id="static_mutation",
        ),
        pytest.param(
            "pure fn f() -> int32:\n    return K.total",
            "E0392",
            "'f' is declared pure but reads the static field 'K.total', which can change",
            id="static_read",
        ),
        pytest.param(
            "pure fn f() -> int32:\n    unsafe:\n        return rand()",
            "E0390",
            "'f' is declared pure but calls 'rand', a C function that is not declared with `& {}`",
            id="c_function",
        ),
        pytest.param(
            "pure fn f() -> int32:\n    return handle asks():\n        effect Ask.ask():\n            print('x')\n            return resume 41\n        effect Ask.list_of() => resume [1]",
            "E0390",
            "'f' is declared pure but prints",
            id="handler_clause",
        ),
        pytest.param(
            "pure fn f(ys: list[int32]) -> int32:\n    return handle lists():\n        effect Ask.ask() => resume 41\n        effect Ask.list_of() => resume ys",
            "E0391",
            "'f' is declared pure but changes a value that comes from a handler or a `perform`",
            id="value_through_a_handler",
        ),
        pytest.param(
            "pure fn f() -> int32:\n    return 5nn",
            "E0390",
            "'f' is declared pure but calls 'noisy', which prints",
            id="literal",
        ),
        pytest.param(
            "pure fn f() -> int32:\n    return Ctor2(3).v",
            "E0390",
            "'f' is declared pure but calls 'Ctor2.new', which prints",
            id="constructor",
        ),
        pytest.param(
            "pure fn f() -> int32:\n    return Init().v",
            "E0390",
            "'f' is declared pure but calls 'Init', which prints",
            id="field_initializer",
        ),
        pytest.param(
            "pure fn f(q: Quiet) -> int32:\n    return q.me().v",
            "E0390",
            "'f' is declared pure but can call the override 'Loud.me', which prints",
            id="override_of_a_callee",
        ),
        pytest.param(
            "pure fn f(g: Callable[int32, int32]) -> int32:\n    return g(1)",
            "E0390",
            "'f' is declared pure but calls 'g', whose type does not end with `& {}`",
            id="callable_parameter",
        ),
        pytest.param(
            "pure fn f(xs: list[int32]) -> Iterator[int32]:\n    return xs |> transform(lambda x => noisy(x))",
            "E0390",
            "'f' is declared pure but calls a lambda, which prints",
            id="stage_callback",
        ),
        pytest.param(
            "pure fn f(xs: list[int32]) -> int32:\n    xs.append(3)\n    return 1",
            "E0391",
            "'f' is declared pure but changes its parameter 'xs'",
            id="parameter_method",
        ),
        pytest.param(
            "pure fn f(xs: list[int32]) -> int64:\n    let ys = xs\n    return bad_push(ys)",
            "E0391",
            "'f' is declared pure but changes its parameter 'xs'",
            id="parameter_alias_and_callee",
        ),
        pytest.param(
            "pure fn f(k: K) -> int32:\n    k.chain().chain().n := 3\n    return 1",
            "E0391",
            "'f' is declared pure but changes its parameter 'k'",
            id="returned_alias",
        ),
        pytest.param(
            "pure fn f(k: K) -> int32:\n    let t = (k, 1)\n    let (j, _) = t\n    j.xs.append(4)\n    return 1",
            "E0391",
            "'f' is declared pure but changes its parameter 'k'",
            id="alias_in_a_tuple",
        ),
        pytest.param(
            "pure fn f(ks: list[K]) -> int32:\n    let mine: list[K] = []\n    for k in ks:\n        mine.append(k)\n    mine.get(0).n := 2\n    return 1",
            "E0391",
            "'f' is declared pure but changes its parameter 'ks'",
            id="alias_in_a_list",
        ),
        pytest.param(
            "pure fn f(k: K, b: bool) -> int32:\n    let c = b ? k : K()\n    c.n := 9\n    return 1",
            "E0391",
            "'f' is declared pure but changes its parameter 'k'",
            id="alias_in_one_branch",
        ),
        pytest.param(
            "pure fn f(ks: list[K]) -> int32:\n    let last = K()\n    for k in ks:\n        last.n := 1\n        last := k\n    return 1",
            "E0391",
            "'f' is declared pure but changes its parameter 'ks'",
            id="alias_from_the_last_iteration",
        ),
        pytest.param(
            "pure fn f(o: Option[list[int32]]) -> int64:\n    return match o:\n        None => 0\n        xs: list[int32] => bad_push(xs)",
            "E0391",
            "'f' is declared pure but changes its parameter 'o'",
            id="matched_value",
        ),
        pytest.param(
            "pure fn f(o: Option[K]) -> int32:\n    let r = o?.chain()\n    let k = r ?? K()\n    k.n := 1\n    return 1",
            "E0391",
            "'f' is declared pure but changes its parameter 'o'",
            id="optional_member",
        ),
        pytest.param(
            "pure fn f(xs: list[int32]) -> int32:\n    fn inner() -> None:\n        xs.append(2)\n    inner()\n    return 3",
            "E0391",
            "'f' is declared pure but changes its parameter 'xs'",
            id="local_function",
        ),
        pytest.param(
            "fn f() -> int32:\n    let ys = [1]\n    pure fn inner() -> None:\n        ys.append(2)\n    inner()\n    return 3",
            "E0391",
            "'inner' is declared pure but changes a value of the function around it",
            id="pure_local_function",
        ),
        pytest.param(
            "pure fn f(a: K, b: K) -> int32:\n    let j = any(a, b)\n    j.n := 5\n    return 1",
            "E0391",
            "'f' is declared pure but changes its parameter 'a'",
            id="junction_field",
        ),
        pytest.param(
            "pure fn f(xs: list[int32]) -> Iterator[int32]:\n    yield 1\n    xs.append(3)",
            "E0391",
            "'f' is declared pure but changes its parameter 'xs'",
            id="generator",
        ),
        pytest.param(
            "pure fn f(it: Iterator[int32]) -> Result[int32, PipelineError]:\n    for x in it:\n        return Ok(x)\n    return Ok(0)",
            "E0391",
            "'f' is declared pure but changes its parameter 'it'",
            id="iterator_parameter",
        ),
        pytest.param(
            "fn f() -> int32:\n    let g = lambda x: int32 -> int32 & {} => noisy(x)\n    return g(1)",
            "E0390",
            "The lambda is declared pure but calls 'noisy', which prints",
            id="pure_lambda",
        ),
        pytest.param(
            "class M:\n    pub n: int32 = 0\n    pure fn f(self) -> None:\n        self.n += 1",
            "E0391",
            "'f' is declared pure but changes `self`",
            id="method",
        ),
        pytest.param(
            "pure fn f(n: int32) -> bool:\n    return n == 0 ? true : g(n - 1)\nfn g(n: int32) -> bool:\n    print(n)\n    return f(n)",
            "E0390",
            "'f' is declared pure but calls 'g', which prints",
            id="mutual_recursion",
        ),
    ],
)
def test_an_effect_of_a_pure_function_is_an_error(purity_errors, source: str, code: str, message: str) -> None:
    assert [(found, text) for found, _, text in purity_errors(f"{DECLARATIONS}{source}\n")] == [(code, message)]


def test_an_indirect_effect_names_the_call_and_every_step(analyze_program) -> None:
    source = """fn log(x: int32) -> int32:
    print(x)
    return x
fn deep(x: int32) -> int32:
    return log(x)
pure fn f(x: int32) -> int32:
    return x + deep(x)
"""
    with pytest.raises(ExceptionGroup) as raised:
        analyze_program(source)
    [error] = raised.value.exceptions
    assert (error.line, error.column) == (7, 16)
    assert error.note == "'deep' calls 'log' at line 5; 'log' prints at line 2"


def test_a_change_in_another_module_makes_a_variable_unreadable(purity_errors) -> None:
    library = """export let shared: list[int32] = [1]
export pure fn count() -> int64:
    return shared.len()
export fn give() -> list[int32]:
    return shared
"""
    source = "import library\nfn main() -> None:\n    print(library.count())\n"
    assert purity_errors(source, library=library) == []
    found = purity_errors(f"{source}    library.give().append(2)\n", library=library)
    assert found == [("E0392", 3, "'count' is declared pure but reads the module variable 'shared', which can change")]


@pytest.mark.parametrize(
    ("body", "text"),
    [
        ("async fn", "let _ = await io.read_line()"),
        ("fn", "let _ = env.get('HOME')"),
        ("fn", "let _ = io.stdout()"),
    ],
)
def test_natives_that_work_outside_of_the_program_are_effects(purity_errors, body: str, text: str) -> None:
    source = f"import std.files.io as io\nimport std.chrono.time as time\nimport std.system.env as env\npure {body} f() -> None:\n    {text}\n"
    assert [code for code, _, _ in purity_errors(source)] == ["E0390"]


def test_natives_that_only_compute_are_pure(purity_errors) -> None:
    source = """import std.formats.encoding as encoding
import std.files.io as io
import std.chrono.time as time
import std.numbers.math as math
pure fn f(x: float64, text: string) -> float64:
    let buffer = io.buffer('')
    let _ = buffer.write(text)
    return math.sqrt(x) + math.floor(x)
pure fn g(text: string) -> list[byte]:
    return encoding.utf8(text.trim())
"""
    assert purity_errors(source) == []
