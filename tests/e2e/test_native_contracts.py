"""Contracts at run time: when each clause runs, and what a broken one reports."""

from __future__ import annotations

from pathlib import Path
from textwrap import dedent

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program, run_program, run_with_asan


# Coverage: docs/examples/04-expert/30-contracts.sl
pytestmark = [pytest.mark.e2e, E2E_SKIP]


def report(clause: str, line: str, *rest: str) -> str:
    return "\n  ".join([f"contract violated: {clause}", f"--> program.sl:{line}", *rest]) + "\n"


def check_failure(tmp_path: Path, source: str, stdout: str, stderr: str, *, optimize: bool = False) -> None:
    result = run_program(tmp_path, source, capture_native_output=True, optimize=optimize)
    assert (result.returncode, result.stdout, result.stderr) == (-6, stdout, stderr)


CLAMP = """\
fn clamp(x: int32, low: int32, high: int32 = 9) -> int32:
    requires low <= high, 'the bounds are in order'
    ensures low <= result <= high
    if x == 0:
        return -5
    return min(max(x, low), high)
"""


@pytest.mark.parametrize("optimize", [False, True])
def test_a_broken_requires_blames_the_caller(tmp_path: Path, optimize: bool) -> None:
    source = f"{CLAMP}\nfn main() -> None:\n    print(clamp(12, 3))\n    let low = 10\n    print(clamp(1, low))\n"
    place = ("2:5", "caller: program.sl:11:11", "blame: caller")
    expected = report("requires low <= high: the bounds are in order", *place)
    check_failure(tmp_path, source, "9\n", expected, optimize=optimize)


def test_a_broken_ensures_blames_the_function(tmp_path: Path) -> None:
    source = f"{CLAMP}\nfn main() -> None:\n    print(clamp(0, 1))\n"
    check_failure(tmp_path, source, "", report("ensures low <= result <= high", "3:5", "blame: function"))


def test_a_broken_invariant_names_the_literal(tmp_path: Path) -> None:
    source = """\
record Span:
    low: int32 = 0
    high: int32
    invariant low <= high

record Box[T]:
    item: T
    count: int32
    invariant count > 0

fn main() -> None:
    let span = Span { high: 3 }
    let moved = Span { ...span, low: 2 }
    print(moved)
    print(Box { item: 'a', count: moved.low })
    print(Span { ...moved, high: 1 })
"""
    expected = report("invariant low <= high", "4:5", "literal: program.sl:16:11", "blame: record literal")
    check_failure(tmp_path, source, "Span { low: 2, high: 3 }\nBox { item: a, count: 2 }\n", expected)


def test_ensures_runs_for_each_return_after_finally(tmp_path: Path) -> None:
    source = """\
fn parse(text: string) -> Result[int32, string]:
    if text == 'one':
        return Ok(1)
    return Err('no number')

pure fn shown(result: Result[int32, string]) -> bool:
    return match result:
        Ok(value) => value > 0
        Err(reason) => reason == ''

fn read(text: string) -> Result[int32, string]:
    ensures shown(result)
    try:
        let value = try parse(text)
        return Ok(value)
    finally:
        print('closed')

fn main() -> None:
    print(read('one'))
    print(read('two'))
"""
    expected = report("ensures shown(result)", "12:5", "blame: function")
    check_failure(tmp_path, source, "closed\nOk(1)\nclosed\n", expected)


def test_the_place_is_left_out_of_an_indirect_call(tmp_path: Path) -> None:
    source = """\
fn half(x: int32) -> int32:
    requires x % 2 == 0
    return x // 2

fn twice(f: Callable[int32, int32], x: int32) -> int32:
    return f(f(x))

fn main() -> None:
    let g = half
    print(g(4))
    print(twice(half, 6))
"""
    check_failure(tmp_path, source, "2\n", report("requires x % 2 == 0", "2:5", "blame: caller"))


def test_a_stop_inside_a_clause_names_the_clause(tmp_path: Path) -> None:
    source = """\
fn share(total: int32, people: int32) -> int32:
    requires total // people > 0
    return total // people

fn main() -> None:
    let nobody = 0
    print(share(8, 2))
    print(share(8, nobody))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert result.stderr == (
        "Runtime error: division by zero\n  --> program.sl:2:20\n"
        "inside contract: requires total // people > 0\n  --> program.sl:2:5\n"
    )


def test_a_clause_that_breaks_another_contract_reports_both(tmp_path: Path) -> None:
    source = """\
pure fn root(x: int32) -> int32:
    requires x >= 0
    return x // 2

fn use(x: int32) -> int32:
    requires root(x) < 10
    return x

fn main() -> None:
    let x = 4
    print(use(x))
    print(use(x - 5))
"""
    expected = report("requires x >= 0", "2:5", "caller: program.sl:6:14", "blame: caller")
    expected += "inside contract: requires root(x) < 10\n  --> program.sl:6:5\n"
    check_failure(tmp_path, source, "4\n", expected)


CLASSES = """\
abstract class Shape[T]:
    pub fn grow(self, tag: T, by: int32) -> int32:
        requires by > 0
        ensures result > by
        pass

class Square(Shape[string]):
    side: int32
    pub fn new(side: int32) -> None:
        requires side > 0
        self.side = side
    pub override fn grow(self, tag: string, by: int32) -> int32:
        ensures result == self.side
        self.side := self.side + by - 1
        return self.side
    pub static fn made(side: int32) -> Square:
        requires side < 5
        return Square(side)

class Named(Square):
    pub name: string
    pub fn new(side: int32, name: string) -> None:
        requires name != ''
        super(side)
        self.name = name
    pub override fn grow(self, tag: string, by: int32) -> int32:
        return super.grow(tag, by)

protocol Grows:
    fn grow(self, tag: string, by: int32) -> int32

fn through(shape: Grows, by: int32) -> int32:
    return shape.grow('t', by)

fn main() -> None:
    let zero = 0
    let shape: Shape[string] = Named(3, 'n')
    print(shape.grow('s', 4))
    print(Square.made(2).grow('s', 2 + 1))
"""


@pytest.mark.parametrize(
    ("last", "expected"),
    [
        ("print(shape.grow('s', zero))", ("requires by > 0", "3:9", "caller: program.sl:40:17", "blame: caller")),
        ("print(through(Square(2), zero))", ("requires by > 0", "3:9", "blame: caller")),
        ("print(Square(1).grow('s', 2))", ("ensures result > by", "4:9", "blame: function")),
        ("print(Named(zero, 'n').name)", ("requires side > 0", "10:9", "caller: program.sl:24:9", "blame: caller")),
        ("print(Named(1, `{''}`).name)", ("requires name != ''", "23:9", "caller: program.sl:40:11", "blame: caller")),
        ("print(Square.made(zero + 7))", ("requires side < 5", "17:9", "caller: program.sl:40:18", "blame: caller")),
    ],
)
def test_methods_overrides_and_constructors(tmp_path: Path, last: str, expected: tuple[str, ...]) -> None:
    check_failure(tmp_path, f"{CLASSES}    {last}\n", "6\n4\n", report(*expected))


def test_generic_and_local_functions(tmp_path: Path) -> None:
    source = """\
fn pick[T](items: list[T], count: int64) -> list[T]:
    requires count <= len(items)
    ensures len(result) >= count
    return items

fn main() -> None:
    let limit = 3
    fn climb[T](from_value: int32, tag: T) -> int32:
        requires from_value <= limit
        ensures result == limit
        return from_value == limit ? from_value : climb(from_value + 1, tag)
    print(pick(['a', 'b'], 2))
    print(pick([1.5], 1))
    print(climb(0, 'x'))
    print(climb(limit + 1, 2.5))
"""
    expected = report("requires from_value <= limit", "9:9", "caller: program.sl:15:11", "blame: caller")
    check_failure(tmp_path, source, "[a, b]\n[1.5]\n3\n", expected)


def test_a_task_and_a_generator_check_at_the_call(tmp_path: Path) -> None:
    source = """\
fn count(n: int32) -> iterator[int32]:
    requires n > 0
    let i = 0
    loop i < n:
        yield i
        i := i + 1

async fn double(n: int32) -> int32:
    requires n > 0
    return n * 2

async fn main() -> Result[None, PipelineError]:
    for i in count(2):
        print(i)
    print(await double(4))
    let zero = 0
    let task = double(zero)
    print('not reached')
    print(await task)
    return Ok(None)
"""
    expected = report("requires n > 0", "9:5", "caller: program.sl:17:16", "blame: caller")
    check_failure(tmp_path, source, "0\n1\n8\n", expected)


def test_effects_check_each_finished_copy_and_skip_an_abort(tmp_path: Path) -> None:
    source = """\
effect Choice:
    fn pick() -> int32:
        ...

fn choose(by: int32) -> int32 & {Choice}:
    requires by > 0
    ensures result < 7
    let picked: int32 = perform Choice.pick()
    return picked + by

class Chooser:
    last: int32 = 0
    pub fn choose(self, by: int32) -> int32 & {Choice}:
        requires by > self.last
        ensures result == self.last
        self.last := perform Choice.pick() + by
        return self.last

fn main() -> None:
    let both: int32 = handle choose(1):
        effect Choice.pick():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(both)
    let stopped: int32 = handle choose(1):
        effect Choice.pick() => abort 50
    print(stopped)
    let chooser = Chooser()
    let chosen: int32 = handle chooser.choose(2):
        effect Choice.pick() => resume 5
    print(chosen)
    let failed: int32 = handle choose(1):
        effect Choice.pick():
            let first: int32 = resume 2
            print(first)
            let second: int32 = resume 6
            return first + second
"""
    check_failure(tmp_path, source, "7\n50\n7\n3\n", report("ensures result < 7", "7:5", "blame: function"))


def test_an_effectful_constructor_checks_first(tmp_path: Path) -> None:
    source = """\
effect Ask:
    fn ask() -> int32:
        ...

class Base:
    pub base: int32
    fn new(base: int32) -> None:
        requires base > 1
        self.base = base

class Sub(Base):
    pub value: int32
    fn new(value: int32) -> None & {Ask}:
        requires value > 0
        super(value)
        self.value = perform Ask.ask() + value

fn build(value: int32) -> int32 & {Ask}:
    let sub = Sub(value)
    return sub.value + sub.base

fn main() -> None:
    let first: int32 = handle build(3):
        effect Ask.ask() => resume 5
    print(first)
    let second: int32 = handle build(first - 11):
        effect Ask.ask() => resume 5
"""
    expected = report("requires value > 0", "14:9", "caller: program.sl:19:15", "blame: caller")
    check_failure(tmp_path, source, "11\n", expected)


def test_decorators_c_exports_and_finishing_functions_keep_the_contract(tmp_path: Path) -> None:
    source = """\
export extern 'C' fn half_of(x: int32) -> int32:
    requires x > 1
    return x // 2

fn doubled(f: Callable[int32, int32]) -> Callable[int32, int32]:
    return lambda x => f(x) * 2

@doubled
fn next(x: int32) -> int32:
    requires x > 0
    ensures result == x + 1
    return x + 1

@finishes(names)
fn close(names: list[string]) -> int64:
    requires len(names) > 0
    ensures result > 0
    let count = len(names)
    names.clear()
    return count

fn main() -> None:
    print(half_of(4))
    print(next(2))
    linear let names = ['a', 'b']
    print(close(names))
    linear let nothing: list[string] = []
    print(close(nothing))
"""
    expected = report("requires len(names) > 0", "16:5", "caller: program.sl:28:11", "blame: caller")
    check_failure(tmp_path, source, "2\n6\n2\n", expected)


def test_imported_contracts(tmp_path: Path) -> None:
    (tmp_path / "shapes.sl").write_text(
        dedent("""\
        const LIMIT: int32 = 10

        pure fn small(n: int32) -> bool:
            return n < LIMIT

        export record Pair[T]:
            item: T
            count: int32
            invariant small(count)

        export class Counter:
            total: int32 = 0
            pub fn add(self, by: int32) -> int32:
                requires small(by)
                ensures small(self.total)
                self.total := self.total + by
                return self.total

        export fn first[T](item: T, count: int32 = 4) -> Pair[T]:
            requires count > 0
            return Pair { item: item, count: count }
        """)
    )
    source = """\
import shapes
from shapes import Counter, Pair

class Twice(Counter):
    pub override fn add(self, by: int32) -> int32:
        super.add(by)
        return super.add(by)

fn main() -> None:
    print(shapes.first('a'))
    print(Pair { item: 1.5, count: 2 })
    let counter: Counter = Twice()
    print(counter.add(4))
    print(counter.add(1))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.stdout == "Pair { item: a, count: 4 }\nPair { item: 1.5, count: 2 }\n8\n"
    assert result.stderr == "contract violated: ensures small(self.total)\n  --> shapes.sl:15:9\n  blame: function\n"


def test_the_test_runner_reports_a_broken_contract(tmp_path: Path) -> None:
    program = tmp_path / "program.sl"
    program.write_text(
        f"{CLAMP}\ntest 'holds':\n    assert clamp(4, 1) == 4\n\ntest 'breaks':\n    let low = 10\n    clamp(4, low)\n"
    )
    result = compile_program(program, tmp_path / "build", "--test")
    assert result.returncode == 1
    assert "test holds ... ok" in result.stdout and "test breaks ... FAILED" in result.stdout
    assert "contract violated: requires low <= high" in result.stdout + result.stderr


@pytest.mark.parametrize("optimize", [False, True])
def test_contracts_release_what_they_read(tmp_path: Path, optimize: bool) -> None:
    source = """\
record Named[T]:
    name: string
    items: list[T]
    invariant len(name) > 0 and len(items) < 5

class Log:
    lines: list[string] = []
    pub fn add(self, line: string) -> list[string]:
        requires `{line}!` != '!'
        ensures len(result) == len(self.lines) and result != ['']
        self.lines.append(line)
        return [...self.lines]

fn join(left: string, right: string = 'end') -> Result[string, string]:
    requires left != right
    ensures `{result}` != ''
    if left == 'bad':
        return Err(`{left} {right}`)
    return Ok(`{left} {right}`)

fn main() -> None:
    let log = Log()
    print(log.add(`a{1}`))
    print(log.add('b'))
    print(join('x'))
    print(join('bad', `y{2}`))
    let named = Named { name: `n{3}`, items: [`i{4}`] }
    print(Named { ...named, items: ['k', `l{5}`] })
"""
    expected = "[a1]\n[a1, b]\nOk(x end)\nErr(bad y2)\nNamed { name: n3, items: [k, l5] }\n"
    run_with_asan(tmp_path, source, expected, optimize=optimize)


def test_generator_requires_runs_before_the_first_item(tmp_path: Path) -> None:
    source = """\
fn numbers(n: int32) -> Iterator[int32]:
    requires n > 0
    yield n

fn main() -> None:
    let n = 0
    let items = numbers(n)
    print('not reached')
    print(next(items))
"""
    expected = report("requires n > 0", "2:5", "caller: program.sl:7:17", "blame: caller")
    check_failure(tmp_path, source, "", expected)


def test_an_abort_does_not_check_a_dummy_return_value(tmp_path: Path) -> None:
    source = """\
effect Ask:
    fn read() -> int32:
        ...

fn positive() -> int32 & {Ask}:
    ensures result > 0
    return perform Ask.read()

fn main() -> None:
    let stopped: int32 = handle positive():
        effect Ask.read() => abort 42
    print(stopped)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "42\n"


@pytest.mark.parametrize("part", ["week", "year"])
def test_literal_membership_checks_calls_and_record_invariants(tmp_path: Path, part: str) -> None:
    source = f"""\
const KIND = 'week'
record Step:
    part: string
    invariant part in {{'day', KIND}}

fn valid(part: string) -> bool:
    requires part in {{'day', KIND}}
    return true

fn main() -> None:
    print(valid(part='{part}'))
    print(Step {{ part: '{part}' }}.part)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if part == "week":
        assert result.returncode == 0, result.stderr
        assert result.stdout == "true\nweek\n"
    else:
        assert result.returncode != 0
        assert "E0401" in result.stderr
        assert "This call breaks the contract of 'valid'" in result.stderr
        assert "This value breaks the contract of 'Step'" in result.stderr


@pytest.mark.parametrize(("clause", "value"), [("requires", "x"), ("ensures", "result")])
def test_generic_contract_checks_the_concrete_equality(tmp_path: Path, clause: str, value: str) -> None:
    source = f"""class Loud:
    pub fn equals(self, other: Self) -> bool:
        print(1)
        return true
fn same[T](x: T) -> T:
    {clause} {value} == {value}
    return x
fn main() -> None:
    let _ = same(Loud())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0393" in result.stderr
    assert f"The `{clause}` clause of 'same' must be pure but 'Loud.equals' is not" in result.stderr
