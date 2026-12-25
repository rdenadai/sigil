"""Values of a type whose name a local variable, a parameter, or a local function hides.

docs/examples/02-intermediate/11-classes.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

DECLARATIONS = """protocol Named:
    name: string
    fn label(self) -> string:
        ...

protocol Source[T]:
    fn get(self) -> T:
        ...

record Point:
    name: string = 'p'

@derive(Comparable, Stringable)
class Tag:
    pub name: string = 't'
    pub n: int32 = 2
    pub fn label(self) -> string:
        return self.name

class Tags:
    pub fn get(self) -> Tag:
        return Tag()

fn point() -> Point:
    return Point { }

fn tag() -> Tag:
    return Tag()

fn tags() -> Tags:
    return Tags()

fn named() -> Named:
    return Tag()

fn row(item: { name: string, ... }) -> string:
    return item.name

fn shown(item: Named) -> string:
    return item.label()

fn bounded[T: Named](item: T) -> string:
    return item.label()

fn first[S: Source[Tag]](source: S) -> string:
    return source.get().name
"""

USES = """print(point())
    print(point().name)
    print(row(point()))
    print(point() == point())
    print(tag())
    print(tag() < tag())
    let t = tag()
    t.n += 3
    t.n++
    print(t.n)
    print(t.label())
    print(shown(tag()))
    print(bounded(tag()))
    print(first(tags()))
    let n = named()
    n.name := 'z'
    print(n.label())
    print(any(named(), named()).name == 't')
"""

NAMES = ("Point", "Tag", "Tags", "Named", "Source")


def _main(hide: str) -> str:
    return f"{DECLARATIONS}\nfn main() -> None:\n    {hide}{USES}"


@pytest.mark.parametrize(
    "hide",
    [
        "".join(f"let {name} = 3\n    " for name in NAMES),
        "".join(f"fn {name}() -> int32:\n        return 3\n    " for name in NAMES),
    ],
    ids=["variables", "functions"],
)
def test_a_value_keeps_its_type_where_another_name_hides_it(tmp_path: Path, hide: str) -> None:
    plain, hidden = tmp_path / "plain", tmp_path / "hidden"
    plain.mkdir()
    hidden.mkdir()
    expected = run_program(plain, _main(""))
    assert expected.returncode == 0, expected.stderr
    result = run_program(hidden, _main(hide))
    assert (result.returncode, result.stdout) == (0, expected.stdout), result.stderr
