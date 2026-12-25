"""`MultiMap` with objects, inheritance, loops, and changes, under ASan.

Coverage program: docs/examples/02-intermediate/29-multi-map.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]
IMPORT = "from std.data.collections import MultiMap\n\n"
JOB = """class Job:
    pub name: string

    fn new(name: string):
        self.name = `{name}`

"""


def test_the_values_keep_their_owner_through_every_method(tmp_path: Path) -> None:
    source = """fn main() -> None:
    let jobs = MultiMap[string, Job]()
    let ana = Job('ana')
    jobs.add('a', ana)
    jobs.add('a', Job('bia'))
    jobs.add('b', Job('caio'))
    let missing = Job('missing')
    print(`{jobs.get('a', missing) is ana} {jobs.get('z', missing) is missing} {(jobs.get('b') ?? missing).name}`)
    let found = jobs.get_all('a')
    found.append(missing)
    print(`{len(found)} {len(jobs.get_all('a'))} {len(jobs)}`)
    jobs.set('a', missing)
    print(`{len(jobs)} {jobs.get('a', ana).name} {found.get(1).name}`)
    let taken = jobs.remove('b')
    print(`{taken.get(0).name} {len(jobs)} {'b' in jobs} {len(jobs.remove('b'))}`)
    jobs.clear()
    print(`{len(jobs)} {jobs.get('a') is None} {len(jobs.to_list())}`)
"""
    expected = "true true caio\n3 2 3\n2 missing bia\ncaio 1 false 0\n0 true 0\n"
    run_with_asan(tmp_path, IMPORT + JOB + source, expected)


def test_a_multimap_does_not_share_the_lists_it_starts_with(tmp_path: Path) -> None:
    source = """fn main() -> None:
    let words = ['one']
    let start: map[string, list[string]] = {'a': words, 'none': []}
    let held = MultiMap[string, string](start)
    words.append('two')
    held.add('a', 'three')
    print(`{held.get_all('a')} {words} {'none' in held} {len(held)}`)
    let copy = held.clone()
    copy.add('b', 'four')
    print(`{len(held)} {len(copy)} {copy == held}`)
    let tuple_copy = (held, 1)
    held.clear()
    let (kept, _) = tuple_copy
    print(kept.to_list())
    print(MultiMap[string, string]() == held)
"""
    run_with_asan(
        tmp_path, IMPORT + source, "[one, three] [one, two] false 2\n2 3 false\n[(a, one), (a, three)]\ntrue\n"
    )


def test_keys_keep_their_order_and_a_loop_gives_each_value(tmp_path: Path) -> None:
    source = """fn main() -> Result[None, PipelineError]:
    let held = MultiMap[string, int32]({'b': [1], 'a': [2]})
    held.add('b', 3)
    held.set('b', 4)
    held.add('b', 5)
    for entry in held.iter():
        print(`{entry.key} {entry.value}`)
    for key, value in held:
        print(`{key} {value}`)
        break
    for key in held:
        print(key)
    print([...held].len())
    held.remove('b')
    held.add('b', 6)
    print(held.to_list())
    print(held == MultiMap[string, int32]({'b': [6], 'a': [2]}))
    return Ok(None)
"""
    run_with_asan(tmp_path, IMPORT + source, "b 4\nb 5\na 2\nb 4\nb\na\n3\n[(a, 2), (b, 6)]\ntrue\n")


@pytest.mark.parametrize("change", ["add('x', 9)", "add('new', 9)", "set('a', 9)", "remove('a')", "clear()"])
@pytest.mark.parametrize("names", ["key", "key, value"])
def test_a_change_during_a_loop_is_an_error(tmp_path: Path, change: str, names: str) -> None:
    source = f"""fn main() -> Result[None, PipelineError]:
    let held = MultiMap[string, int32]({{'x': [1], 'a': [2, 3]}})
    for {names} in held:
        held.{change}
    return Ok(None)
"""
    ran = run_program(tmp_path, IMPORT + source, capture_native_output=True)
    assert ran.returncode != 0
    assert "source mutated during iteration" in ran.stdout + ran.stderr


def test_a_subclass_and_values_that_are_an_option(tmp_path: Path) -> None:
    source = """@derive(Cloneable)
class Headers(MultiMap[string, string]):
    pub fn text(self, name: string) -> string:
        return self.get(name, '-')

fn main() -> None:
    let headers = Headers()
    headers.add('a', 'b')
    let copy = headers.clone()
    copy.add('b', 'x')
    print(`{copy.text('b')} {len(headers)}`)
    print(`{headers.text('a')} {headers.text('b')} {headers.get('a', fallback='c')}`)
    let maybe = MultiMap[string, Option[int32]]()
    maybe.add('a', None)
    maybe.add('b', 4)
    print(`{maybe.get('a')} {maybe.get('a', 7)} {maybe.get('b')} {maybe.get('c', 7)} {'a' in maybe}`)
"""
    run_with_asan(tmp_path, IMPORT + source, "x 1\nb - b\nNone None 4 7 true\n")
