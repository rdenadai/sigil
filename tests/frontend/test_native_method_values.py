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
