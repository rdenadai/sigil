"""Pure functions at run time, for docs/examples/04-expert/29-pure-functions.sl: the promise changes no result."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_pure_functions_with_objects_closures_and_pipelines(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """import std.formats.encoding as encoding
import std.files.io as io
import std.numbers.math as math
import std.system.env as env
from std.files.io import Buffer
class Quiet:
    pub v: int64 = 1
    fn show(self) -> string:
        return `Q {self.v}`
    fn grow(self) -> None:
        self.v += 1
class Point:
    pub x: int64 = 0
    pub tags: list[string] = []
    pub inner: Option[Quiet]
    fn norm(self) -> int64:
        return self.x * self.x
    fn move(self, d: int64) -> None:
        self.x += d
    fn tag(self, t: string) -> None:
        self.tags.append(t)
    fn get_tags(self) -> list[string]:
        return self.tags
    fn to_string(self) -> string:
        return `P{self.x}`
class Loud(Point):
    override fn norm(self) -> int64:
        print('loud')
        return 0
class Acc:
    pub total: int64 = 0
    pub seen: list[int64] = []
    pub owner: Point
    fn new(owner: Point):
        self.owner = owner
    fn add(self, v: int64) -> None:
        self.total += v
        self.seen.append(v)
pure fn ok1(p: Point) -> int64:
    let a = Acc(p)
    a.add(3)
    a.add(p.x)
    a.seen.append(1)
    return a.total
pure fn ok2(p: Point) -> string:
    let q = Quiet()
    q.v := p.x
    q.v += 1
    return q.show()
pure fn ok3(x: float64) -> float64:
    return math.sqrt(x)
pure fn ok4(s: string) -> list[byte]:
    return encoding.utf8(s.trim().replace('a', 'b'))
pure fn ok5(xs: list[int64]) -> int64:
    let r = xs |> transform(lambda x => x * 2) |> filter(lambda x => x > 1) |> to_list
    let s = xs |> reduce(int64(0), lambda a, b => a + b)
    return match s:
        Ok(v) => v
        Err(e) => 0
pure fn ok6(n: int32) -> map[int32, list[int32]]:
    let m: map[int32, list[int32]] = {}
    for i in 0..n:
        m.set(i, [i])
        m.get(i, []).append(i)
    return m
pure fn ok7(xs: list[int64]) -> list[int64]:
    xs := []
    xs.append(3)
    return xs
pure fn ok8() -> string:
    let b = io.buffer('')
    let _ = b.write('hi')
    return 'x'
pure fn ok9(n: int64) -> int64:
    let calls: list[int64] = []
    fn note(v: int64) -> int64:
        calls.append(v)
        return v
    note(n)
    note(n + 1)
    let f = lambda v: int64 -> int64 => v + n
    return f(2) + calls.len()
pure fn ok10(f: Callable[int64, int64] & {}) -> int64:
    return f(1)
fn shout(x: int64) -> int64:
    print(x)
    return x
fn main() -> None:
    let p = Point()
    p.x := 3
    print(ok1(p))
    print(ok2(p))
    print(ok3(4.0))
    print(ok4(' aa ').len())
    print(ok5([1, 2]))
    print(ok6(2))
    print(ok7([1]))
    print(ok8())
    print(ok9(5))
    print(ok10(lambda x => x + 9))
""",
        "6\nQ 4\n2\n2\n3\n{0: [0, 0], 1: [1, 1]}\n[3]\nx\n9\n10\n",
    )


def test_pure_function_values_protocols_generics_and_decorators(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Named:
    fn name(self) -> string
protocol PureNamed:
    pure fn name(self) -> string
class Dog:
    fn name(self) -> string:
        return 'dog'
class Shout:
    fn name(self) -> string:
        print('!')
        return 's'
abstract class Shape:
    pure fn area(self) -> int64:
        pass
class Sq(Shape):
    override fn area(self) -> int64:
        return 4
pure fn describe[T: Named](x: T) -> string:
    return x.name()
fn relay[T: Named](x: T) -> string:
    return describe(x)
pure fn wrap[T: Named](x: T) -> string:
    return describe(x)
pure fn strict[T: PureNamed](x: T) -> string:
    return x.name()
pure fn viap(x: PureNamed) -> string:
    return x.name()
pure fn area2(s: Shape) -> int64:
    return s.area() * 2
fn helper(x: int64) -> int64:
    return x + 1
fn noisy(x: int64) -> int64:
    print(x)
    return x
pure fn square(x: int64) -> int64:
    return x * x
pure fn apply(xs: list[int64], f: Callable[int64, int64] & {}) -> list[int64]:
    let out: list[int64] = []
    for x in xs:
        out.append(f(x))
    return out
fn plain(f: Callable[int64, int64]) -> int64:
    return f(2)
class Box[T]:
    value: T
    fn new(value: T):
        self.value = value
    pure fn get(self) -> T:
        return self.value
class NBox[T: Named]:
    value: T
    fn new(value: T):
        self.value = value
    pure fn show(self) -> string:
        return self.value.name()
fn pick(b: bool) -> (Callable[int64, int64] & {}):
    return b ? square : helper
fn pick2(b: bool) -> (Callable[int64, int64] & {}):
    if b:
        return helper
    return lambda x: int64 -> int64 => x
let table: list[Callable[int64, int64] & {}] = [square, helper]
fn log(f: Callable[int64, int64]) -> Callable[int64, int64]:
    return lambda x: int64 -> int64 => f(x)
fn keep(f: Callable[int64, int64] & {}) -> (Callable[int64, int64] & {}):
    return lambda x: int64 -> int64 => f(x)
@keep
pure fn d2(x: int64) -> int64:
    return x
@keep
fn d3(x: int64) -> int64:
    return x
pure fn callsd(x: int64) -> int64:
    return d2(x) + d3(x)
fn main() -> None:
    print(describe(Dog()))
    print(relay(Dog()))
    print(strict(Dog()))
    print(viap(Dog()))
    let xs: list[int64] = [1, 2]
    print(apply(xs, square).len())
    print(apply(xs, helper).len())
    print(apply(xs, lambda x => x + 1).len())
    let h = helper
    print(apply(xs, h).len())
    print(plain(square))
    print(NBox(Dog()).show())
    print(Box(3).get())
    let ff: Callable[int64, int64] = square
    print(apply(xs, ff).len())
    print(area2(Sq()))
    print(callsd(4))
    let k1 = pick(true)
    print(k1(5))
    let k2 = pick2(false)
    print(k2(6))
    let k3 = table.get(1)
    print(k3(7))
    let o: Option[Callable[int64, int64] & {}] = square
    print(o is None)
    let bare: list[Callable[int64, int64]] = [square]
    let k4 = bare.get(0)
    print(k4(3))
""",
        "dog\ndog\ndog\ndog\n2\n2\n2\n2\n4\ndog\n3\n2\n8\n8\n25\n6\n8\nfalse\n9\n",
    )


def test_pure_functions_of_a_module_handlers_tasks_and_generators(tmp_path: Path) -> None:
    (tmp_path / "lib.sl").write_text(
        "const LIMIT = 3\n"
        "export pure fn helper(x: int32) -> int32:\n    return x + LIMIT\n"
        "export pure async fn later(x: int32) -> int32:\n    return helper(x)\n"
        "export pure fn numbers(n: int32) -> Iterator[int32]:\n    for i in 0..n:\n        yield helper(i)\n"
    )
    source = """import lib
effect Ask:
    fn ask() -> int32:
        ...
fn asks() -> int32 & {Ask}:
    return perform Ask.ask() + 1
pure fn handled() -> int32:
    return handle asks():
        effect Ask.ask() => resume 41
async fn main() -> None:
    print(handled())
    print(await lib.later(4))
    match lib.numbers(2) |> to_list:
        Ok(found) => print(found)
        Err(_) => print('failed')
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert (result.stdout, result.stderr) == ("42\n7\n[3, 4]\n", "")


@pytest.mark.parametrize("target", ["square", "noisy"])
def test_pure_callable_argument_checks_the_local_alias(tmp_path: Path, target: str) -> None:
    source = f"""\
fn square(value: int32) -> int32:
    return value * value

fn noisy(value: int32) -> int32:
    print(value)
    return value

fn invoke(f: Callable[int32, int32] & {{}}) -> int32:
    return f(3)

fn main() -> None:
    let op: Callable[int32, int32] = {target}
    print(invoke(op))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if target == "square":
        assert result.returncode == 0, result.stderr
        assert result.stdout == "9\n"
    else:
        assert result.returncode != 0
        assert "E0393" in result.stderr


@pytest.mark.parametrize("origin", ["Cell()", "borrowed"])
def test_pure_scalar_write_needs_a_fresh_receiver(tmp_path: Path, origin: str) -> None:
    source = f"""\
class Cell:
    pub value: int32 = 0

pure fn copy_value(borrowed: Cell) -> int32:
    let result = {origin}
    result.value := borrowed.value + 1
    return result.value

fn main() -> None:
    print(copy_value(Cell()))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if origin == "Cell()":
        assert result.returncode == 0, result.stderr
        assert result.stdout == "1\n"
    else:
        assert result.returncode != 0
        assert "E0391" in result.stderr


@pytest.mark.parametrize("argument", ["", "2"])
def test_only_omitted_protocol_arguments_use_the_default(tmp_path: Path, argument: str) -> None:
    source = f"""\
fn noisy() -> int32:
    print('ran')
    return 1

protocol Base:
    pure fn select(self, value: int32 = noisy()) -> int32

protocol Derived(Base):
    fn size(self) -> int32

class Item:
    pub fn select(self, value: int32) -> int32:
        return value
    pub fn size(self) -> int32:
        return 1

pure fn read(item: Derived) -> int32:
    return item.select({argument})

fn main() -> None:
    print(read(Item()))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if argument:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "2\n"
    else:
        assert result.returncode != 0
        assert "E0390" in result.stderr
        assert "calls 'select' for the default of 'value', which prints" in result.stderr


@pytest.mark.parametrize("operation", ["read", "write"])
def test_pure_list_length_tracks_mutation_through_a_local_alias(tmp_path: Path, operation: str) -> None:
    body = "print(items.get(0))" if operation == "read" else "let alias = VALUES\n    alias.append(2)"
    source = f"""\
const VALUES: list[int32] = [1]

fn use_values(items: list[int32]) -> None:
    {body}

pure fn count() -> int64:
    return VALUES.len()

fn main() -> None:
    use_values(VALUES)
    print(count())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if operation == "read":
        assert result.returncode == 0, result.stderr
        assert result.stdout == "1\n1\n"
    else:
        assert result.returncode != 0
        assert "E0392" in result.stderr
        assert "It changes at line 5" in result.stderr


@pytest.mark.parametrize("noisy", [False, True])
def test_override_inherits_an_ancestor_purity_promise(tmp_path: Path, noisy: bool) -> None:
    body = "print('called')\n        return 3" if noisy else "return 3"
    source = f"""\
abstract class Base:
    pure fn number(self) -> int32:
        pass

class Middle(Base):
    override fn number(self) -> int32:
        return 1

class Leaf(Middle):
    override fn number(self) -> int32:
        {body}

pure fn inspect(value: Base) -> int32:
    return value.number()

fn main() -> None:
    print(inspect(Leaf()))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if noisy:
        assert result.returncode != 0
        assert "E0393" in result.stderr
        assert "'Leaf.number' overrides a pure method but is not pure: it prints" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "3\n"


@pytest.mark.parametrize("slot", ["list", "choice"])
@pytest.mark.parametrize("target", ["inc", "loud"])
def test_nested_pure_callback_checks_every_function(tmp_path: Path, slot: str, target: str) -> None:
    if slot == "list":
        placement = f"""class Table:
    pub callbacks: list[Callable[int32, int32] & {{}}] = [inc, {target}]
"""
        body = "print(Table().callbacks.len())"
    else:
        placement = f"""fn pick(flag: bool) -> (Callable[int32, int32] & {{}}):
    return flag ? inc : {target}
"""
        body = "let chosen = pick(true)\n    print(chosen(1))"
    source = f"""\
fn inc(x: int32) -> int32:
    return x + 1
fn loud(x: int32) -> int32:
    print(x)
    return x
{placement}
fn main() -> None:
    {body}
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if target == "loud":
        assert result.returncode != 0
        assert "E0393" in result.stderr
        assert "loud" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "2\n"


@pytest.mark.parametrize("noisy", [False, True])
def test_generic_purity_follows_overrides_through_a_forwarder(tmp_path: Path, noisy: bool) -> None:
    action = "print(2)" if noisy else "let _ = 2"
    source = f"""\
protocol Sized:
    pure fn size(self) -> int32
class Base:
    pub fn size(self) -> int32:
        return 1
class Sub(Base):
    pub override fn size(self) -> int32:
        {action}
        return 2
pure fn size[T: Sized](x: T) -> int32:
    return x.size()
pure fn forward[T: Sized](x: T) -> int32:
    return size(x)
fn main() -> None:
    let x: Base = Sub()
    print(forward(x))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if noisy:
        assert result.returncode != 0
        assert "E0393" in result.stderr
        assert "'Sub.size' is not pure" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "2\n"


def test_mutable_list_cannot_drop_a_pure_callback_promise(tmp_path: Path) -> None:
    source = """\
pure fn identity(x: int32) -> int32:
    return x
fn main() -> None:
    let promised: list[Callable[int32, int32] & {}] = [identity]
    let ordinary: list[Callable[int32, int32]] = promised
    print(ordinary.len())
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0300" in result.stderr
    assert "Cannot assign list[callable & {}] to list[callable]" in result.stderr


@pytest.mark.parametrize("borrowed", [False, True])
def test_pure_result_alias_reaches_the_callers_argument(tmp_path: Path, borrowed: bool) -> None:
    source = f"""\
fn choose(xs: list[int32]) -> list[int32]:
    return {"xs" if borrowed else "[1]"}
pure fn build(xs: list[int32]) -> int64:
    let ys = choose(xs)
    ys.append(2)
    return ys.len()
fn main() -> None:
    print(build([1]))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if borrowed:
        assert result.returncode != 0
        assert "E0391" in result.stderr
        assert "'build' is declared pure but changes its parameter 'xs'" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout == "2\n"


@pytest.mark.parametrize("noisy", [False, True])
def test_pure_equality_visits_each_objects_method(tmp_path: Path, noisy: bool) -> None:
    source = f"""\
let seen: list[int32] = []
class Item:
    pub fn equals(self, other: Self) -> bool:
        {"seen.append(1)" if noisy else "let _ = 1"}
        return true
pure fn equal(xs: list[Item], ys: list[Item]) -> bool:
    return xs == ys
fn main() -> None:
    print(equal([Item()], [Item()]))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    if noisy:
        assert result.returncode != 0
        assert "E0390" in result.stderr
        assert "changes the module variable 'seen'" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip().lower() == "true"


def test_temporary_call_result_can_alias_a_pure_argument(tmp_path: Path) -> None:
    source = """\
fn pick(xs: list[int32], fresh: bool) -> list[int32]:
    if fresh:
        return [1]
    return xs
pure fn update(xs: list[int32]) -> None:
    pick(xs, false).append(2)
fn main() -> None:
    update([1])
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode != 0
    assert "E0391" in result.stderr
    assert "'update' is declared pure but changes its parameter 'xs'" in result.stderr
