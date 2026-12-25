"""Owned call results; coverage programs: docs/examples/*/11-classes.sl and 08b-collection-iteration-and-control-flow.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

ITEM = """protocol Named:
    name: string

class Item:
    pub name: string
    pub tags: list[string]
    fn new(name: string, tags: list[string]):
        self.name = name
        self.tags = tags
    fn key(self) -> string:
        return `{self.name}x`
    fn items(self) -> list[string]:
        return [self.name, `{self.name}y`]
    fn index(self) -> map[string, string]:
        return {'a': self.name}
    fn copy(self) -> Item:
        return Item(self.name, self.tags)
    fn result(self) -> Result[string, string]:
        return Ok(self.name)

fn success(item: Item) -> Result[string, string]:
    return Ok(item.key())

fn failure(item: Item) -> Result[string, string]:
    return Err(item.key())

fn chained(item: Item) -> Result[string, string]:
    let value = try item.result()
    return Ok(value)

fn rename(item: Item, target: Named) -> None:
    target.name := item.key()
    return None

fn main() -> None:
    let item = Item(`k{1}`, ['w'])
"""


@pytest.mark.parametrize(
    ("statements", "expected"),
    [
        pytest.param(
            """print(len(item.key()))
print(len(item.items()))
print(item.key() |> len)
print(int32(string(len(item.key()))))
print(string(item.key()) == 'k1x')
print(item.key() == item.key())""",
            "3\n2\n3\n3\ntrue\ntrue\n",
            id="operands",
        ),
        pytest.param(
            """for text in item.items():
    print(text)
for letter in item.key():
    print(letter)""",
            "k1\nk1y\nk\n1\nx\n",
            id="loops",
        ),
        pytest.param(
            """let a = match success(item):
    Ok(v) => v
    Err(e) => e
    _ => 'none'
let b = match failure(item):
    Ok(v) => v
    Err(e) => e
    _ => 'none'
let c = match chained(item):
    Ok(v) => v
    Err(e) => e
    _ => 'none'
let d = match item.key():
    'k1x' => 1
    _ => 2
print(`{a} {b} {c} {d}`)""",
            "k1x k1x k1 1\n",
            id="match_subjects",
        ),
        pytest.param(
            """print(item.copy().copy().key())
print(item.copy().name)
let name = item.copy().name
print(name)
print(item.items().get(0))
let second = item.items().get(1)
print(second)""",
            "k1x\nk1\nk1\nk1\nk1y\n",
            id="chains",
        ),
        pytest.param(
            """let values = item.items()
values.append(item.key())
print(values)
print(item.index().get('a', item.key()))
print(len([item.items(), item.tags]))
let keys: set[string] = {item.key(), item.name}
print(keys.contains(item.key()))""",
            "[k1, k1y, k1x]\nk1\n2\ntrue\n",
            id="collections",
        ),
        pytest.param(
            """print(item.items())
item.key()
item.items()
item.copy()
let _ = item.result()
print(len(item.name) == 2 ? item.key() : item.name)
let option: Option[string] = item.copy().key()
let first = 'a'
let second = first := item.key()
print(second)
rename(item, item)
print(item.name)""",
            "[k1, k1y]\nk1x\nk1x\nk1x\n",
            id="statements",
        ),
    ],
)
def test_method_results_have_one_owner(tmp_path, statements: str, expected: str) -> None:
    body = "\n".join(f"    {line}" for line in statements.splitlines())
    run_with_asan(tmp_path, f"{ITEM}{body}\n", expected)


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            """fn texts() -> list[string]:
    return [`a{1}`, 'b']

fn unique() -> set[string]:
    return {`c{1}`}

fn first() -> string:
    for text in texts():
        if text == 'a1':
            return text
    return 'none'

fn main() -> None:
    for text in texts():
        print(text)
    for text in [`d{1}`, 'e']:
        print(text)
    for text in unique():
        print(text)
    print(first())
    for text in texts():
        if text == 'a1':
            break
        print(text)
""",
            "a1\nb\nd1\ne\nc1\na1\n",
            id="temporary_source",
        ),
        pytest.param(
            """fn main() -> None:
    let values = [`a{1}`, 'b', 'c']
    for text in values:
        values := ['q']
        print(text)
    print(values)
""",
            "a1\nb\nc\n[q]\n",
            id="source_reassigned_in_the_body",
        ),
        pytest.param(
            """fn groups(n: int32) -> list[list[string]]:
    return [[`a{n}`], [`b{n}`, 'c']]

fn search(n: int32) -> int32:
    for i in 0..n:
        for group in groups(i):
            for text in group:
                if text == 'b1':
                    return i
                if text == 'a0':
                    continue
                print(text)
    return 9

fn main() -> None:
    print(search(3))
    print(search(1))
""",
            "b0\nc\na1\n1\nb0\nc\n9\n",
            id="nested_sources_with_early_exits",
        ),
        pytest.param(
            """fn main() -> None:
    for i in 0..4:
        let text = `b{i}`
        if text == 'b1':
            let other = `t{i}`
            print(other)
            continue
        if text == 'b0':
            let other = `u{i}`
            print(other)
        else:
            let other = `w{i}`
            if other == 'w2':
                break
            print(other)
        print(text)
""",
            "u0\nb0\nt1\n",
            id="continue_and_break_release_locals",
        ),
        pytest.param(
            """fn load() -> Result[string, string]:
    return Ok(`f{1}`)

fn visit() -> Result[int32, string]:
    for i in 0..4:
        let text = `b{i}`
        try:
            let other = `t{i}`
            if text == 'b1':
                continue
            if text == 'b2':
                break
            let value = try load()
            print(value)
            print(other)
        catch e:
            print(e)
        finally:
            print('finally')
        print(text)
    return Ok(1)

fn main() -> None:
    let result = visit()
    print('end')
""",
            "f1\nt0\nfinally\nb0\nfinally\nfinally\nend\n",
            id="early_exits_through_finally",
        ),
        pytest.param(
            """fn main() -> None:
    let i: int32 = 0
    loop:
        let text = `b{i}`
        i := i + 1
        if i == 2:
            continue
        let other = `z{i}`
        if i > 4:
            break
        print(other)
        print(text)
""",
            "z1\nb0\nz3\nb2\nz4\nb3\n",
            id="unbounded_loop",
        ),
        pytest.param(
            """fn main() -> None:
    let text = `{4}`
    print(int32(`{1}2`))
    print(float64(`{1}.5`))
    print(bool(`true`))
    print(int32(text))
    print(text)
""",
            "12\n1.5\ntrue\n4\n4\n",
            id="parsed_temporaries",
        ),
    ],
)
def test_loops_and_parsers_release_their_source(tmp_path, source: str, expected: str) -> None:
    run_with_asan(tmp_path, source, expected)


def test_call_arguments_release_method_results(tmp_path) -> None:
    run_with_asan(
        tmp_path,
        """class Box:
    pub items: list[int32]
    fn new(items: list[int32]):
        self.items = items
    pub fn first(self, items: list[int32]) -> int32:
        return items.get(0)

fn first(items: list[int32]) -> int32:
    return items.get(0)

fn optional(items: Option[list[int32]]) -> int32:
    return int32(len(items ?? [1, 2]))

fn same[T](value: T) -> T:
    return value

fn main() -> None:
    let nested: list[list[int32]] = [[7]]
    let read: Callable[list[int32], int32] = lambda items: list[int32] => items.get(0)
    print(first(nested.get(0)))
    print(first(items=nested.get(0)))
    print(optional(nested.get(0)))
    print(same(nested.get(0)))
    print(read(nested.get(0)))
    print(Box(nested.get(0)).first(nested.get(0)))
""",
        "7\n7\n1\n[7]\n7\n7\n",
    )


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            """class Source:
    pub fn pair(self) -> any[int32, int32]:
        return any(1, 2)

fn main() -> None:
    let source = Source()
    print(source.pair())
    print(-source.pair())
""",
            "any(1, 2)\nany(-1, -2)\n",
            id="junction_operands",
        ),
        pytest.param(
            """protocol Named:
    names: list[string]

record User:
    names: list[string]

fn first(value: Named) -> string:
    return value.names.get(0)

fn main() -> None:
    let users = [User { names: [`a{1}`] }]
    print(first(users.get(0)))
""",
            "a1\n",
            id="record_as_protocol",
        ),
    ],
)
def test_junctions_and_protocols_release_method_results(tmp_path, source: str, expected: str) -> None:
    run_with_asan(tmp_path, source, expected)
