"""Values of the type `Json` in native programs, under ASan.

Coverage program: docs/examples/02-intermediate/28-json-values.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_literals_conversions_and_reading(tmp_path: Path) -> None:
    source = """
    from std.formats.json import Json

    fn kind(value: Json) -> string:
        return match value:
            None => 'null'
            flag: bool => `bool {flag}`
            number: int64 => `int {number}`
            real: float64 => `float {real}`
            text: string => `text {text}`
            items: list[Json] => `list {len(items)}`
            fields: map[string, Json] => `map {len(fields)}`

    fn main() -> None:
        let small: int32 = 3
        let names: list[string] = [`n{small}`]
        let ages: map[string, int64] = {`Ana{small}`: 41}
        let few: Union[int64, string] = `few{small}`
        let absent: Option[string] = None
        let values: list[Json] = [None, true, small, 1.5, `x{small}`, names, ages, few, absent, {'a': [[]]}]
        for value in values:
            print(kind(value))
        let order: map[string, Json] = {'id': 7, 'tags': ['a', `b{small}`], 'note': None}
        order.set('id', 8)
        order.set('ages', ages)
        let copy: Json = order
        ages.set('Bia', 7)
        print(order)
        print(order.get('missing', 0))
        let tags = order.get('tags', None)
        if tags is list[Json]:
            tags.append({'c': `d{small}`})
        print(copy)
    """
    expected = (
        "null\nbool true\nint 3\nfloat 1.5\ntext x3\nlist 1\nmap 1\ntext few3\nnull\nmap 1\n"
        "{id: 8, tags: [a, b3], note: None, ages: {Ana3: 41}}\n0\n"
        "{id: 8, tags: [a, b3, {c: d3}], note: None, ages: {Ana3: 41}}\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_json_goes_through_every_kind_of_code(tmp_path: Path) -> None:
    source = """
    from std.formats.json import Json
    import std.concurrent.worker as worker
    from std.concurrent.worker import WorkerError

    record Row:
        name: string
        data: Json

    enum Tree[T]:
        Leaf { value: T }
        Node { parts: list[Tree[T]] }

    protocol ToJson:
        fn to_json(self) -> Json:
            ...

    class Box[T]:
        item: T
        fn new(self, item: T) -> None:
            self.item = item
        fn get(self) -> T:
            return self.item

    class Point:
        x: int64 = 1
        fn to_json(self) -> Json:
            return {'x': self.x}

    effect Ask:
        fn next() -> Json:
            ...

    fn show(value: ToJson) -> None:
        print(value.to_json())

    fn wrap[T](value: T) -> list[T]:
        return [value]

    fn twice(value: Json) -> Json:
        return [value, value]

    fn parts(value: Json) -> Iterator[Json]:
        if value is list[Json]:
            for part in value:
                yield part

    fn ask() -> Json & {Ask}:
        let first = perform Ask.next()
        return [first, 1]

    async fn main() -> Result[None, WorkerError]:
        let n = 1
        let value: Json = {'a': [`b{n}`]}
        let row = Row { name: `r{n}`, data: value }
        print(row)
        print(row == Row { name: 'r1', data: {'a': ['b1']} })
        let tree: Tree[Json] = Tree.Node { parts: [Tree.Leaf { value: value }] }
        print(tree)
        show(Point())
        print(Box[Json](value).get())
        print(wrap(wrap(value)))
        print(to_list(parts([value, None])))
        print(handle ask():
            effect Ask.next() => resume value)
        print(try await worker.join(try worker.spawn(twice, value)))
        let copy = value.clone()
        print(copy == value)
        let pair: tuple[Json, int32] = (value, 2)
        print(pair)
        return Ok(None)
    """
    expected = (
        "Row { name: r1, data: {a: [b1]} }\ntrue\nNode { parts: [Leaf { value: {a: [b1]} }] }\n{x: 1}\n"
        "{a: [b1]}\n[[{a: [b1]}]]\nOk([{a: [b1]}, None])\n[{a: [b1]}, 1]\n[{a: [b1]}, {a: [b1]}]\ntrue\n"
        "({a: [b1]}, 2)\n"
    )
    run_with_asan(tmp_path, source, expected)


DEEP = """
from std.formats.json import Json

fn deep(levels: int32) -> Json:
    let value: Json = None
    for level in 0..levels:
        value := (level % 2 == 0) ? [value] : {'a': value}
    return value

"""


def test_ten_thousand_levels_fit_in_the_stack(tmp_path: Path) -> None:
    """ASan makes each frame some times larger, so this runs without it."""
    source = f"""{DEEP}
fn main() -> None:
    let value = deep(10000)
    print(len(string(value)))
    let copy = value.clone()
    print(copy == value)
"""
    result = run_program(tmp_path, source)
    assert (result.returncode, result.stdout) == (0, "35004\ntrue\n"), result.stderr


@pytest.mark.parametrize(
    "lines",
    (
        "let value = deep(1000000)",
        "let value: map[string, Json] = {}\n    value.set('self', value)\n    print(value)",
        "let value: list[Json] = []\n    value.append(value)\n    print(value.clone() == value)",
    ),
)
def test_a_value_without_an_end_stops_with_the_usual_message(tmp_path: Path, lines: str) -> None:
    result = run_program(tmp_path, f"{DEEP}\nfn main() -> None:\n    {lines}\n")
    assert result.returncode != 0
    assert "Runtime error: stack overflow" in result.stderr


def test_a_value_that_only_holds_itself_can_be_used(tmp_path: Path) -> None:
    source = f"""{DEEP}
fn main() -> None:
    let value: map[string, Json] = {{'a': 1}}
    value.set('self', value)
    print(len(value))
    value.remove('self')
    print(value)
"""
    run_with_asan(tmp_path, source, "2\n{a: 1}\n")


def test_generated_values(tmp_path: Path) -> None:
    program = tmp_path / "program.sl"
    program.write_text("""from std.formats.json import Json

test 'a copy is equal'(value: Json, fields: map[string, Json], items: list[Json]):
    assert_eq(value.clone(), value)
    assert_eq(fields.clone(), fields)
    assert_eq(string(items), string(items.clone()))
""")
    result = compile_program(program, tmp_path / "build", "--test")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ok (100 cases)" in result.stdout + result.stderr
