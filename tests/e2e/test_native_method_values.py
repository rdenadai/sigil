"""Native tests of methods as values. Coverage program: docs/examples/02-intermediate/35-methods-as-values.sl."""

from __future__ import annotations

from pathlib import Path

from tests.e2e.native_harness import E2E_SKIP, compile_program, run_with_asan

pytestmark = E2E_SKIP

CLASSES = """
class Node[T]:
    pub item: T
    pub next: Option[Node[T]] = None

    fn new(item: T):
        self.item = item

    pub fn get(self) -> T:
        return self.item

    pub fn swap(self, item: T) -> T:
        let old = self.item
        self.item := item
        return old

    pub fn pair[U](self, other: U) -> tuple[T, U]:
        return (self.item, other)

    pub static fn of(item: T) -> Node[T]:
        return Node(item)

class Named(Node[string]):
    fn new(item: string):
        super(item)

    pub override fn get(self) -> string:
        return `named {self.item}`

"""


def test_the_object_lives_as_long_as_the_function(tmp_path: Path) -> None:
    source = f"""{CLASSES}
fn kept(name: string) -> Callable[string]:
    let node = Node(`{{name}}!`)
    return node.get

fn pick(first: bool, node: Node[string]) -> Callable[string]:
    return first ? node.get : Node('new').get

fn main() -> None:
    let get = kept('a')
    print(get())
    print(get())
    let texts: list[Callable[string]] = []
    for number in 0..3:
        texts.append(Node(`number {{number}}`).get)
    for text in texts:
        print(text())
    let node = Node('old')
    let swap = node.swap
    print(swap(`new {{node.item}}`))
    print(node.item)
    let chosen = pick(true, node)
    print(chosen())
    let made = pick(false, node)
    print(made())
    node.next := Node('second')
    let maybe = node.next?.get ?? node.get
    print(maybe())
    let parent: Node[string] = Named('child')
    let of_child = parent.get
    print(of_child())
    let pair = node.pair[list[string]]
    print(pair(['x']))
    let written: Callable[string, tuple[string, string]] = node.pair
    print(written('y'))
    let build = Node[string].of
    print(build('built').get())
"""
    expected = (
        "a!\na!\nnumber 0\nnumber 1\nnumber 2\nold\nnew old\nnew old\nnew\nsecond\nnamed child\n"
        "(new old, [x])\n(new old, y)\nbuilt\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_methods_of_the_types_of_the_language(tmp_path: Path) -> None:
    source = """
record Point:
    x: int32

enum Color:
    Red

type Port = int32 where value > 0

fn main() -> Result[None, Error]:
    let words = ['a']
    let add = words.append
    add(`b{1}`)
    words := ['other']
    add('c')
    let show = words.to_string
    print(show())
    let sizes = {'a': 1}
    let get = sizes.get
    print(get('a', 0) + get('b', 5))
    print(try [['a', 'b'], ['c']] |> transform(', '.join) |> to_list())
    print(try ['1', '2'] |> transform(int32.parse) |> to_list())
    let equals = Point { x: 1 }.equals
    print(equals(Point { x: 1 }))
    let name = Color.Red.to_string
    print(name())
    let port = Port.from
    print(match port(5):
        Ok(value) => value
        Err(_) => 0)
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "[other]\n6\n[a, b, c]\n[Ok(1), Ok(2)]\ntrue\nRed\n5\n")


def test_effects_async_and_contracts_stay_with_the_method(tmp_path: Path) -> None:
    source = """
import std.chrono.time as time

effect Log:
    fn log(text: string) -> string:
        ...

class Worker:
    name: string
    fn new(name: string):
        self.name = name

    pub fn work(self, step: int32) -> string & {Log}:
        return perform Log.log(`{self.name} {step}`)

    pub async fn later(self, step: int32) -> string:
        await time.sleep(time.milliseconds(1.0))
        return `{self.name} {step}`

    pub fn small(self, step: int32) -> int32:
        requires step < 10
        return step

fn twice(work: Callable[int32, string] & {Log}) -> string & {Log}:
    return `{work(1)}, {work(2)}`

async fn both(work: Callable[int32, Task[string]]) -> string:
    let first = await work(1)
    return `{first}, {await work(2)}`

async fn main() -> None:
    let worked = handle twice(Worker('w').work):
        effect Log.log(text) => resume `<{text}>`
    print(worked)
    print(await both(Worker('a').later))
    let small = Worker('s').small
    print(small(9))
"""
    run_with_asan(tmp_path, source, "<w 1>, <w 2>\na 1, a 2\n9\n")
    broken = tmp_path / "broken.sl"
    broken.write_text(source.replace("small(9)", "small(10)"))
    result = compile_program(broken, tmp_path / "broken", "--run")
    assert result.returncode != 0
    assert "contract violated: requires step < 10" in result.stderr


def test_a_method_through_a_module_and_a_type_parameter(tmp_path: Path) -> None:
    (tmp_path / "tools.sl").write_text(
        "module tools\n\nexport class Tool:\n    name: string\n    fn new(name: string):\n        self.name = name\n"
        "    pub fn show(self) -> string:\n        return self.name\n"
        "    pub static fn twice(value: int32) -> int32:\n        return 2 * value\n\n"
        "export let shared = Tool('shared')\n"
    )
    source = """
import tools

protocol Shown:
    fn show(self) -> string:
        ...

fn of_bound[T: Shown](thing: T) -> Callable[string]:
    return thing.show

fn of_protocol(thing: Shown) -> Callable[string]:
    return thing.show

fn main() -> None:
    let shared = tools.shared.show
    print(shared())
    let twice = tools.Tool.twice
    print(twice(4))
    let bound = of_bound(tools.Tool('bound'))
    print(bound())
    let through = of_protocol(tools.Tool('protocol'))
    print(through())
"""
    run_with_asan(tmp_path, source, "shared\n8\nbound\nprotocol\n")


def test_the_methods_of_json(tmp_path: Path) -> None:
    source = """
from std.formats.json import Json, FromJson, ToJson

@derive(FromJson, ToJson)
record User:
    name: string

fn main() -> Result[None, Error]:
    let user = User { name: 'Ana' }
    let write = user.to_json
    print(write())
    let numbers = [1, 2].to_json
    print(numbers())
    let read = User.from_json
    print(read(user.to_json()))
    return Ok(None)
"""
    run_with_asan(tmp_path, source, "{name: Ana}\n[1, 2]\nOk(User { name: Ana })\n")
