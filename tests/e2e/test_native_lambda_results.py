"""A lambda converts its body to its return type, as a return statement does."""

from pathlib import Path

from tests.e2e.native_harness import run_with_asan
from tests.e2e.native_harness import E2E_SKIP
import pytest

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_lambda_body_is_converted_to_the_return_type(tmp_path: Path) -> None:
    # docs/examples/01-basics/07-functions.sl
    run_with_asan(
        tmp_path,
        """protocol Named:
    fn name(self) -> string:
        ...

class A:
    pub n: int32

    fn new(n: int32):
        self.n = n

    pub fn name(self) -> string:
        return `a{self.n}`

class B(A):
    fn new(n: int32):
        super(n)

    pub override fn name(self) -> string:
        return `b{self.n}`

fn ok(x: int32) -> Result[int32, string]:
    return Ok(x)

fn run(f: Callable[int32, None]) -> None:
    f(1)

fn double(x: int32) -> int32:
    return x * 2

fn main() -> None:
    let some = lambda x: int32 -> Option[int32] => x
    print(some(1) ?? 0)
    let text = lambda x: string -> Option[string] => x
    print(text(`t{1}`) ?? 'none')
    let fresh = lambda x: int32 -> Option[string] => `f{x}`
    print(fresh(2) ?? 'none')
    let either = lambda x: int32 -> Union[int32, string] => `u{x}`
    print(either(3) is string)
    let named = lambda x: int32 -> Named => A(x)
    print(named(4).name())
    let base: Callable[int32, A] = lambda x => B(x)
    print(base(5).name())
    let wide = lambda x: int32 -> Result[int64, string] => ok(x)
    match wide(6):
        Ok(value) => print(value)
        Err(error) => print(error)
    let member = lambda x: int32 -> bool => x == any(1, 2)
    print(member(2))
    let dropped = lambda x: int32 -> None => double(x)
    run(dropped)
    let again: Callable[int32, None] = dropped
    again(1)
    let managed = lambda x: int32 => `m{x}`
    print(managed(7))
""",
        "1\nt1\nf2\ntrue\na4\nb5\n6\ntrue\nm7\n",
    )


def test_each_declared_place_gives_a_lambda_its_types(tmp_path: Path) -> None:
    # docs/examples/01-basics/07-functions.sl
    run_with_asan(
        tmp_path,
        """class Shown:
    pub plain: Callable[int32, string] = lambda n => `{n}`
    pub given: Callable[int32, string]
    pub fn new(given: Callable[int32, string]):
        self.given = given
    pub fn both(self) -> string:
        let plain = self.plain
        let given = self.given
        return `{plain(1)} {given(2)}`

effect Ask:
    fn ask(show: Callable[int32, string]) -> string:
        ...

fn asked(name: string) -> string & {Ask}:
    return perform Ask.ask(lambda n => `{name}{n}`)

fn main() -> None:
    let name = `x{1}`
    let shown = Shown(lambda n => `{name}{n}`)
    print(shown.both())
    shown.plain := lambda n => `{name}!{n}`
    print(shown.both())
    let shows: list[Callable[int32, string]] = [lambda n => `{name}?{n}`]
    shows.append(lambda n => `{name}+{n}`)
    for index, show in shows:
        print(show(3))
    let named: map[string, Callable[int32, string]] = {'a': lambda n => `{name}:{n}`}
    named.set('b', lambda n => `{name};{n}`)
    let found = named.get('c', lambda n => `{name}#{n}`)
    print(found(4))
    let maybe: Option[Callable[int32, string]] = lambda n => `{name}/{n}`
    let kept = maybe ?? found
    print(kept(5))
    print(handle asked(name):
        effect Ask.ask(show) => resume show(6))
""",
        "1 x12\nx1!1 x12\nx1?3\nx1+3\nx1#4\nx1/5\nx16\n",
    )
