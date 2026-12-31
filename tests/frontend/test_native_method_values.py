"""Exercise bound method values in the standalone compiler."""

from pathlib import Path

import pytest

from src.runtime_sources import RuntimeParts
from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_bound_methods_retain_the_receiver_and_dispatch(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Named:
    fn name(self) -> string:
        ...

class Tool:
    pub fn name(self) -> string:
        return 'tool'

class Hammer(Tool):
    pub override fn name(self) -> string:
        return 'hammer'

class Users:
    names: list[string]
    fn new(names: list[string]):
        self.names = names
    pub fn show(self, before: string) -> string:
        return `{before}{', '.join(self.names)}`
    pub static fn double(value: int32) -> int32:
        return 2 * value
    pub async fn load(self, id: int32) -> string:
        return `later: {id}`

fn runner(answer: Callable[string, string], before: string) -> string:
    return answer(before)
fn name_of(thing: Named) -> Callable[string]:
    return thing.name
async fn main() -> Result[None, Error]:
    let group = Users(['Ana', 'Bia'])
    let saved = group.show
    group := Users([])
    print(saved('saved: '))
    print(runner(Users(['Caio']).show, 'temporary: '))
    let hammer: Tool = Hammer()
    let named = name_of(hammer)
    print(named())
    let double = Users.double
    print(double(3))
    let load = group.load
    print(await load(4))
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path, runtime=RuntimeParts(async_runtime=True, event_loop=True))
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "saved: Ana, Bia\ntemporary: Caio\nhammer\n6\nlater: 4\n",
        "",
    )


@pytest.mark.e2e
def test_native_specializes_generic_bound_methods(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Box[T]:
    pub item: T
    fn new(item: T):
        self.item = item
    pub fn pair[U](self, other: U) -> tuple[T, U]:
        return (self.item, other)
    pub static fn identity[U](value: U) -> U:
        return value
fn main():
    let box = Box(5)
    let plain = box.pair[bool]
    let contextual: Callable[bool, tuple[int32, bool]] = box.pair
    print(plain(true))
    print(contextual(false))
    let full: Callable[list[int32], tuple[int32, list[int32]]] = box.pair[list[int32]]
    print(full([1, 2]))
    let static_ref = Box[int32].identity[bool]
    print(static_ref(false))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "(5, true)\n(5, false)\n(5, [1, 2])\nfalse\n", "")


@pytest.mark.e2e
def test_native_uses_builtin_method_values_as_pipeline_callbacks(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main() -> Result[None, PipelineError]:
    let parse = int32.parse
    print(parse('41'))
    let default = int32.default
    print(default())
    for line in [['a', 'b'], ['c']] |> transform(','.join):
        print(line)
    let letters: list[string] = []
    let append = letters.append
    letters := []
    try ['q', 'w'] |> each(append)
    print(letters)
    try ['r', 's'] |> each(letters.append)
    print(letters)
    return Ok(None)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "Ok(41)\n0\na,b\nc\n[]\n[r, s]\n", "")


@pytest.mark.e2e
def test_native_dispatches_effectful_methods_and_propagates_abort(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

class Base:
    pub fn run(self, value: int32) -> int32 & {Choice}:
        try:
            return perform Choice.pick(value)
        finally:
            print('cleanup')
    pub static fn static_pick(value: int32) -> int32 & {Choice}:
        return perform Choice.pick(value)
    pub fn generic[U](self, original: U) -> tuple[U, int32] & {Choice}:
        return (original, perform Choice.pick(5))

class Pure(Base):
    pub override fn run(self, value: int32) -> int32:
        return value + 50

class Inherited(Base):
    pub override fn run(self, value: int32) -> int32 & {Choice}:
        return super.run(value + 1)

fn across(value: Base, number: int32) -> int32 & {Choice}:
    return value.run(number)

fn main():
    let direct = handle across(Inherited(), 1):
        effect Choice.pick(number) => resume number + 2
    print(direct)
    let base: Base = Pure()
    let pure = base.run
    let dispatched = handle pure(3):
        effect Choice.pick(number) => resume -number
    print(dispatched)
    let real = Base().run
    let cancelled = handle real(6):
        effect Choice.pick(number) => abort number * 2
    print(cancelled)
    let stat = Base.static_pick
    let static_value = handle stat(9):
        effect Choice.pick(number) => resume number + 1
    print(static_value)
    let real_base = Base()
    let generic = real_base.generic[bool]
    let pair = handle generic(true):
        effect Choice.pick(number) => resume number + 10
    print(pair)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "cleanup\n4\n53\ncleanup\n12\n10\n(true, 15)\n", "")


@pytest.mark.e2e
def test_native_dispatches_effectful_super_using_c3_order(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Ask:
    fn get(value: int32) -> int32:
        ...

class Root:
    pub fn select(self, value: int32) -> int32 & {Ask}:
        return perform Ask.get(value)
class Left(Root):
    pub override fn select(self, value: int32) -> int32 & {Ask}:
        try:
            return super.select(value + 10)
        finally:
            print('left')
class Right(Root):
    pub override fn select(self, value: int32) -> int32 & {Ask}:
        return value + 100
class Diamond(Left, Right):
    pass
fn main():
    let from_left: Root = Left()
    let left = handle from_left.select(1):
        effect Ask.get(value) => resume value + 3
    print(left)
    let from_diamond: Root = Diamond()
    let diamond = handle from_diamond.select(1):
        effect Ask.get(value) => resume value + 3
    print(diamond)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "left\n14\nleft\n111\n", "")


@pytest.mark.e2e
def test_native_runs_class_operators_with_effects(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """effect Adjust:
    fn adjust(value: int32) -> int32:
        ...
class Meter:
    pub value: int32
    fn new(value: int32):
        self.value = value
    pub fn add(self, other: Self) -> Self & {Adjust}:
        return Meter(perform Adjust.adjust(self.value + other.value))
    pub fn negate(self) -> Self & {Adjust}:
        return Meter(perform Adjust.adjust(-self.value))
fn main():
    let sum = handle Meter(2) + Meter(3):
        effect Adjust.adjust(total) => resume total * 10
    print(sum.value)
    let negative = handle -Meter(8):
        effect Adjust.adjust(value) => abort Meter(value * 3)
    print(negative.value)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "50\n-24\n", "")


@pytest.mark.e2e
def test_native_dispatches_one_call_site_with_both_vtable_formats(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Base:
    pub fn number(self) -> int32:
        return 10
class Single(Base):
    pub override fn number(self) -> int32:
        return 20
class Extra:
    pub fn other(self) -> int32:
        return 99
class Multiple(Extra, Base):
    pub override fn number(self) -> int32:
        return 30

fn read(obj: Base) -> int32:
    return obj.number() + 1

fn main():
    print(read(Single()))
    print(read(Multiple()))
    print(read(Base()))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "21\n31\n11\n", "")


@pytest.mark.e2e
def test_constructor_local_function_returns_its_own_value(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Counter:
    pub value: int32

    fn new(value: int32):
        fn twice(x: int32) -> int32:
            return x * 2
        self.value = twice(value)
        if value > 1:
            return self
        self.value := 0

fn main() -> None:
    print(Counter(3).value)
    print(Counter(1).value)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "6\n0\n", "")
