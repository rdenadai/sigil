"""A call without a value is an element of type None: the call is made, and the collection has that element.

Coverage: docs/examples/04-expert/26-iterators.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_every_literal_calls_what_gives_its_none(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn said(x: string) -> None:
    print(x)

fn fails(x: string) -> Result[None, string]:
    print(x)
    return Err(`{x}!`)

fn stopped() -> Result[None, string]:
    let a = [said('s'), try fails('t'), said('never')]
    print(`{a}`)
    return Ok(None)

fn main() -> None:
    let a = [said('a'), None, said('b')]
    print(`{a}`)
    let v0 = {said('c'), said('d')}
    print(`{v0}`)
    let v1 = {'k': said('e'), 'l': None}
    print(`{v1}`)
    let v2 = {said('f'): 1}
    print(`{v2}`)
    print(`{![said('g'), said('h')]}`)
    print(`{[...a, said('i')]}`)
    let options: list[Option[None]] = [said('j'), None]
    print(options.len())
    a.append(said('k'))
    print(`{[a, [said('l')]]} {[(said('m'), 1)]}`)
    print(a.contains(said('n')))
    let _ = ['o', 'p'] |> each(said)
    print(stopped())
""",
        "a\nb\n[None, None, None]\nc\nd\n{None}\ne\n{k: None, l: None}\nf\n{None: 1}\ng\nh\n[None, None]\n"
        "i\n[None, None, None, None]\nj\n2\nk\nl\nm\n[[None, None, None, None], [None]] [(None, 1)]\nn\ntrue\n"
        "o\np\ns\nt\nErr(t!)\n",
    )


def test_an_effect_a_task_a_method_and_a_generic_function(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Log:
    fn log(x: string) -> None:
        ...
fn note(x: string) -> None & {Log}:
    perform Log.log(x)
async fn later(x: string) -> None:
    print(x)
class K:
    pub fn say(self, x: string) -> None:
        print(x)
fn each_one[T](make: Callable[T]) -> list[T]:
    return [make(), make()]
fn run() -> None & {Log}:
    let a = [note('a'), perform Log.log('b')]
    print(`{a}`)
    let b = {'k': note('c'), 'l': perform Log.log('d')}
    print(`{b}`)
    let c = [...a, note('e')]
    print(c.len())
async fn main() -> None:
    handle run():
        effect Log.log(x) => resume print(x)
    let k = K()
    print(`{[k.say('m'), None]} {[await later('w')]}`)
    print(each_one(lambda => k.say('g')).len())
    if [k.say('i')].len() == 1:
        print('one')
""",
        "a\nb\n[None, None]\nc\nd\n{k: None, l: None}\ne\n3\nm\nw\n[None, None] [None]\ng\ng\n2\ni\none\n",
    )


def test_collection_lookup_keeps_present_none_distinct_from_absence(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn state(x: Option[None]) -> string:
    return x is None ? 'absent' : 'present'

fn main():
    let items: list[None] = [None, None]
    print(state(items.pop()))
    print(state(items.pop_first()))
    print(state(items.pop()))
    print(state(items.pop_first()))
    let entries: map[int32, None] = {1: None}
    print(state(entries.get(1)))
    print(state(entries.get(2)))
    print(state(entries.remove(1)))
    print(state(entries.remove(1)))
""",
        "present\npresent\nabsent\nabsent\npresent\nabsent\npresent\nabsent\n",
    )
