"""Records, and classes with `from_json` and `to_json`, as JSON documents.

Coverage program: docs/examples/02-intermediate/28c-json-records.sl.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, require_libuv, run_program, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

IMPORTS = "import std.formats.json as json\nfrom std.formats.json import FromJson, Json, JsonError, ToJson\n\n"

# `again` reads a text as a T and writes it, and gives the message of an error.
AGAIN = """
fn again[T: FromJson & ToJson](text: string) -> string:
    return match read_and_write[T](text):
        Ok(found) => found
        Err(error) => `{error.message} | {error.path} {error.line} {error.column}`

fn read_and_write[T: FromJson & ToJson](text: string) -> Result[string, JsonError]:
    return json.dump(try json.parse_as[T](text))

"""

PERSON = """
type Port = int32 where 1 <= value <= 65535

@derive(FromJson, ToJson)
record Address:
    city: string
    number: Option[int32]

@derive(FromJson, ToJson)
record Person:
    name: string
    address: Address
    homes: list[Address] = []
    named: map[string, Address] = {}
    ports: list[Port] = [80]
    more: map[string, Option[list[Port]]] = {}
    extra: Json
"""


def _shown(cases: list[tuple[str, str, str]]) -> tuple[str, str]:
    """The `main` that prints each text of `(type, text, output)` after `again`, and what it prints."""
    lines = "".join(f"    print(again[{kind}]('{text}'))\n" for kind, text, _ in cases)
    return f"fn main() -> None:\n{lines}", "".join(f"{output}\n" for *_, output in cases)


def test_an_error_inside_nested_records_has_a_path_and_leaks_nothing(tmp_path: Path) -> None:
    good = '"name":"Ana","address":{"city":"Rio"}'
    cases = [
        (
            f'{{{good},"new":[1],"homes":[{{"city":"x","number":3}}],"extra":{{"a":[1,null]}}}}',
            '{"name":"Ana","address":{"city":"Rio","number":null},"homes":[{"city":"x","number":3}],"named":{},'
            '"ports":[80],"more":{},"extra":{"a":[1,null]}}',
        ),
        ('{"name":"Ana","address":{"city":null}}', "address.city: expected a text but got null | address.city 0 0"),
        ('{"name":"Ana"}', "address: the field is missing | address 0 0"),
        ('{"name":"Ana","address":[1]}', "address: expected an object but got an array | address 0 0"),
        (f'{{{good},"homes":[{{"city":"a"}},{{}}]}}', "homes[1].city: the field is missing | homes[1].city 0 0"),
        (
            f'{{{good},"named":{{"x: y":{{"city":"a","number":"b"}}}}}}',
            "named.x: y.number: expected an integer but got a text | named.x: y.number 0 0",
        ),
        (f'{{{good},"ports":[1,2,0]}}', "ports[2]: Port requires 1 <= value <= 65535 | ports[2] 0 0"),
        (
            f'{{{good},"more":{{"a":null,"b":[7,70000]}}}}',
            "more.b[1]: Port requires 1 <= value <= 65535 | more.b[1] 0 0",
        ),
        ("[1]", "expected an object but got an array |  0 0"),
        ('{"name" 1}', "line 1, column 9: expected ':' but got a number |  1 9"),
    ]
    main, expected = _shown([("Person", text, output) for text, output in cases])
    run_with_asan(tmp_path, IMPORTS + PERSON + AGAIN + main, expected)


def test_every_type_of_a_field(tmp_path: Path) -> None:
    record = """
@derive(FromJson, ToJson)
record Many:
    flag: bool
    small: byte
    tiny: int8
    number: int32
    big: int64
    single: float32
    double: float64
    text: string
    maybe: Option[list[Option[int32]]]
"""
    good = {
        "flag": "true",
        "small": "255",
        "tiny": "-128",
        "number": "2147483647",
        "big": "-9223372036854775808",
        "single": "0.5",
        "double": "0.1",
        "text": '"é"',
        "maybe": "[1,null]",
    }

    def text(**changed: str) -> str:
        return "{" + ",".join(f'"{name}":{value}' for name, value in {**good, **changed}.items()) + "}"

    wrong = [
        ("flag", "1", "expected true or false but got 1"),
        ("small", "256", "a byte cannot hold 256"),
        ("small", "-1", "a byte cannot hold -1"),
        ("tiny", "128", "an int8 cannot hold 128"),
        ("number", "2147483648", "an int32 cannot hold 2147483648"),
        ("number", "1.0", "expected an integer but got 1.0"),
        ("single", "1e39", "a float32 cannot hold 1e+39"),
        ("double", '"1"', "expected a number but got a text"),
        ("text", "1", "expected a text but got 1"),
    ]
    cases = [("Many", text(), text()), ("Many", text(double="3"), text(double="3.0"))]
    cases += [("Many", text(**{name: value}), f"{name}: {message} | {name} 0 0") for name, value, message in wrong]
    main, expected = _shown(cases)
    run_with_asan(tmp_path, IMPORTS + record + AGAIN + main, expected)


def test_defaults_invariants_and_names_of_the_generated_code(tmp_path: Path) -> None:
    source = """
const value: int32 = 6

fn start() -> int32:
    print('start')
    return 7

@derive(ToJson, FromJson)
record Odd:
    first: int32 = start()
    plain = 3
    made_: string = 'text'
    fields_: int32 = value
    text0: list[int32] = [1]
    value: int32 = value
    from_json: Option[Option[int32]] = None

@derive(FromJson, ToJson)
record Range:
    low: int32
    high: int32
    invariant low <= high
    invariant low >= 0

@derive(FromJson, ToJson)
record Pair[T: Hashable]:
    first: T
    others: list[Option[T]]
    invariant others.len() < 3
"""
    cases = [
        ("Odd", '{"first":1}', '"plain":3,"made_":"text","fields_":6,"text0":[1],"value":6,"from_json":null}'),
        ("Odd", '{"plain":"x"}', "plain: expected an integer but got a text | plain 0 0"),
        ("Range", '{"low":1,"high":2}', '{"low":1,"high":2}'),
        ("Range", '{"low":3,"high":2}', "Range breaks its invariant low <= high |  0 0"),
        ("Range", '{"low":-1,"high":2}', "Range breaks its invariant low >= 0 |  0 0"),
        ("list[Range]", '[{"low":3,"high":2}]', "[0]: Range breaks its invariant low <= high | [0] 0 0"),
        ("Pair[string]", '{"first":"a","others":["b",null]}', '{"first":"a","others":["b",null]}'),
        ("Pair[string]", '{"first":"a","others":["b",1]}', "others[1]: expected a text but got 1 | others[1] 0 0"),
        (
            "Pair[int32]",
            '{"first":1,"others":[1,2,3]}',
            "Pair breaks its invariant others.len() < 3 |  0 0",
        ),
    ]
    main, expected = _shown(cases)
    expected = expected.replace('"plain":3,"made_"', '{"first":1,"plain":3,"made_"', 1).replace(
        "plain: ", "start\nplain: "
    )
    run_with_asan(tmp_path, IMPORTS + source + AGAIN + main, expected)


def test_classes_have_the_two_methods_by_hand(tmp_path: Path) -> None:
    source = """
class Color:
    pub name: string

    fn new(self, name: string):
        self.name = name

    pub static fn from_json(value: Json) -> Result[Color, JsonError]:
        return match value:
            name: string => Ok(Color(name))
            _ => Err(JsonError { message: 'a color is a text' })

    pub fn to_json(self) -> Json:
        return self.name

class Tint(Color):
    fn new(self, name: string):
        super(name)

    pub override fn to_json(self) -> Json:
        print('Tint.to_json')
        return ['tint', self.name]

fn written(value: ToJson) -> string:
    return match json.dump(value):
        Ok(text) => text
        Err(error) => error.message

fn main() -> None:
    print(again[Color]('"red"'))
    print(again[map[string, list[Color]]]('{"a":["red","blue"]}'))
    print(again[map[string, list[Color]]]('{"a":["red",{"b":["c"]}]}'))
    let color = Color('red')
    let tint: Color = Tint('pink')
    print(written(color))
    print(written(tint))
    print(json.dump([color, tint]))
    print(json.dump({'one': color}))
"""
    expected = """"red"
{"a":["red","blue"]}
a[1]: a color is a text | a[1] 0 0
"red"
Tint.to_json
["tint","pink"]
Tint.to_json
Ok(["red",["tint","pink"]])
Ok({"one":"red"})
"""
    run_with_asan(tmp_path, IMPORTS + AGAIN + source, expected)


def test_a_literal_is_written_as_a_json(tmp_path: Path) -> None:
    source = """
@derive(ToJson)
record Point:
    x: int32

@derive(ToJson)
record Line:
    start: Point
    name: string

class Holder:
    line: Line

    fn new(self, line: Line):
        self.line = line

    pub fn point(self) -> Point:
        return self.line.start

    pub fn show(self) -> None:
        print(json.dump([self.line.start]))
        print(json.dump({'name': self.line.name, 'none': None}))

fn origin() -> Point:
    return Point { x: 0 }

fn both[T: ToJson](value: T) -> None:
    print(json.dump([value, value]))

fn main() -> None:
    let id = 7
    let ids: list[int32] = [1, 2]
    let point = Point { x: 1 }
    let mixed: Union[int64, string] = 'u'
    print(json.dump({'id': 7, 'note': None}))
    print(json.dump({'id': id, 'note': None, 'more': {'a': [1, 'x', id]}}))
    print(json.dump([1, 'x']))
    print(json.dump(0.1))
    print(json.dump(-3, 2))
    print(json.dump(None))
    print(json.dump(id > 3 ? [1, None] : []))
    print(json.dump([]))
    print(json.dump(mixed))
    print(json.dump([ids, [3]]))
    print(json.dump([point]))
    print(json.dump({'p': point}))
    print(json.dump([Point { x: 2 }]))
    let line = Line { start: point, name: 'l' }
    print(json.dump({'start': line.start}))
    print(json.dump({'start': line.start.x, 'more': None}))
    print(json.dump([origin()]))
    let holder = Holder(line)
    print(json.dump([holder.point()]))
    holder.show()
    both(point)
    both(1)
    print(point.to_json())
    print(ids.to_json())
    print(origin().to_json())
    print([`a{id}`, 'c'].to_json())
    print(int8.from_json(300))
"""
    expected = """Ok({"id":7,"note":null})
Ok({"id":7,"note":null,"more":{"a":[1,"x",7]}})
Ok([1,"x"])
Ok(0.1)
Ok(-3)
Ok(null)
Ok([1,null])
Ok([])
Ok("u")
Ok([[1,2],[3]])
Ok([{"x":1}])
Ok({"p":{"x":1}})
Ok([{"x":2}])
Ok({"start":{"x":1}})
Ok({"start":1,"more":null})
Ok([{"x":0}])
Ok([{"x":1}])
Ok([{"x":1}])
Ok({"name":"l","none":null})
Ok([{"x":1},{"x":1}])
Ok([1,1])
{x: 1}
[1, 2]
{x: 0}
[a7, c]
Err(JsonError { message: an int8 cannot hold 300, line: 0, column: 0, path:  })
"""
    run_with_asan(tmp_path, IMPORTS + source, expected)


def test_records_of_another_module_in_a_task_and_a_worker(tmp_path: Path) -> None:
    require_libuv()
    (tmp_path / "shapes.sl").write_text(
        "module shapes\n\nfrom std.formats.json import FromJson, ToJson\n\nconst START: int32 = 5\n\n"
        "type Small = int32 where value < 10\n\n"
        "@derive(FromJson, ToJson)\nexport record Point:\n    x: int32\n    y: int32 = START\n    size: Small = 3\n",
        encoding="utf-8",
    )
    source = f"""import std.concurrent.worker as worker
from shapes import Point
{IMPORTS}
@derive(FromJson, ToJson)
record Line:
    points: list[Point]
{AGAIN}
async fn later(text: string) -> string:
    return again[Line](text)

fn first(text: string) -> string:
    return again[Line](text)

async fn main() -> Result[None, worker.WorkerError]:
    print(await later('{{"points":[{{"x":1}}]}}'))
    print(try await worker.join(try worker.spawn(first, '{{"points":[{{"x":1,"size":10}}]}}')))
    return Ok(None)
"""
    result = run_program(tmp_path, source)
    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        '{"points":[{"x":1,"y":5,"size":3}]}\npoints[0].size: Small requires value < 10 | points[0].size 0 0\n'
    )


def test_a_type_parameter_can_name_the_protocols_already(tmp_path: Path) -> None:
    source = (
        """import std.formats.json as json
from std.formats.json import FromJson, Json, JsonError, ToJson, ToJson as Writable

protocol Both(FromJson, ToJson):
    fn label(self) -> string

@derive(ToJson)
record One[T: ToJson]:
    item: T

@derive(ToJson, FromJson)
record Two[T: FromJson & ToJson]:
    item: T
    more: list[Option[T]]

@derive(FromJson, ToJson)
record Half[T: ToJson]:
    item: T

@derive(FromJson, ToJson)
record Named[T: Hashable & Writable, U: json.ToJson]:
    item: T
    other: U

@derive(FromJson, ToJson)
record Other[K: Stringable & Hashable]:
    item: K

@derive(FromJson, ToJson)
record Own[T: Both]:
    item: T

@derive(FromJson, ToJson)
record Every[T: FromJson & Both & ToJson]:
    item: T
"""
        + AGAIN
        + """
fn main() -> None:
    print(json.dump(One { item: 1 }))
    print(again[Two[int32]]('{"item":1,"more":[2,null]}'))
    print(again[Two[int32]]('{"item":1,"more":[2,"x"]}'))
    print(again[Half[string]]('{"item":"a"}'))
    print(again[Named[string, int32]]('{"item":"a","other":2}'))
    print(again[Other[int32]]('{"item":3}'))
"""
    )
    expected = """Ok({"item":1})
{"item":1,"more":[2,null]}
more[1]: expected an integer but got a text | more[1] 0 0
{"item":"a"}
{"item":"a","other":2}
{"item":3}
"""
    run_with_asan(tmp_path, source, expected)


def test_an_enum_is_the_name_of_its_variant(tmp_path: Path) -> None:
    """In every place, also in generic code, for an enum of another module, and for one whose type rules out a variant."""
    (tmp_path / "levels.sl").write_text("module levels\n\nexport enum Level:\n    Info\n    Debug\n")
    source = f"""{IMPORTS}from levels import Level

enum Tag[T]:
    Text -> Tag[string]
    Whole -> Tag[int32]
    Real -> Tag[int32]

@derive(FromJson, ToJson)
record Box[T]:
    value: T

@derive(FromJson, ToJson)
record Log:
    level: Level = Level.Debug
    more: list[Level]
    one: Option[Level]
    by: map[string, Level]
    tag: Tag[int32] = Tag.Real
{AGAIN}
fn main() -> None:
    print(again[Log]('{{"level": "Info", "more": ["Debug", "Info"], "one": "Info", "by": {{"a": "Debug"}}, "tag": "Whole"}}'))
    print(again[Log]('{{"more": [], "by": {{}}}}'))
    print(again[Log]('{{"more": ["Info", "info"], "by": {{}}}}'))
    print(again[Log]('{{"more": [], "by": {{"a": null}}}}'))
    print(again[Log]('{{"more": [], "by": {{}}, "tag": "Text"}}'))
    print(again[list[Level]]('["Debug"]'))
    print(again[Box[Level]]('{{"value": "Debug"}}'))
    print(again[Level]('"Trace"'))
    print(json.dump(Level.Info))
    print(json.dump({{'a': Level.Debug}}))
    print(Level.Info.to_json())
"""
    names = "expected one of 'Info', 'Debug' but got"
    run_with_asan(
        tmp_path,
        source,
        '{"level":"Info","more":["Debug","Info"],"one":"Info","by":{"a":"Debug"},"tag":"Whole"}\n'
        '{"level":"Debug","more":[],"one":null,"by":{},"tag":"Real"}\n'
        f"more[1]: {names} a text | more[1] 0 0\n"
        f"by.a: {names} null | by.a 0 0\n"
        "tag: expected one of 'Whole', 'Real' but got a text | tag 0 0\n"
        '["Debug"]\n{"value":"Debug"}\n'
        f"{names} a text |  0 0\n"
        'Ok("Info")\nOk({"a":"Debug"})\nInfo\n',
    )


def test_a_field_of_type_none_is_a_null(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        IMPORTS
        + AGAIN
        + """
@derive(FromJson, ToJson)
record Reply[T]:
    answer: T
    note: None
    every: list[None] = []

fn main() -> None:
    print(again[Reply[None]]('{"answer":null,"note":null,"every":[null,null]}'))
    print(again[Reply[int64]]('{"answer":4}'))
    print(again[Reply[None]]('{"answer":5,"note":null}'))
    print(None.to_json())
""",
        '{"answer":null,"note":null,"every":[null,null]}\n{"answer":4,"note":null,"every":[]}\n'
        "answer: expected null but got 5 | answer 0 0\nNone\n",
    )
