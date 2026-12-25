"""Refinement types: where a value enters one, and what its operations lose."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.analyzer.refinements.erasure import erase_refinements
from src.analyzer.types import INT32, CollectionType, MapType
from tests.analyzer.purity.programs import analyze, errors


# Coverage: docs/examples/04-expert/31-refinement-types.sl
HEAD = """\
type Port = int32 where 1 <= value <= 65535
type Small = Port where value < 1024
type Other = int32 where value > 0
type Name = string where 0 < len(value) <= 8
type Pair = tuple[int32, int32] where first(value) < 9
type Items = tuple[int32, ...] where len(value) == 2
record Item:
    price: int32
record Box[T]:
    v: T
type Card = Item where value.price > 0
type Full = Box[int32] where value.v > 0
pure fn first(pair: tuple[int32, int32]) -> int32:
    let (x, _) = pair
    return x
fn take(port: Port) -> None:
    print(port)
fn maybe_take(port: Option[Port]) -> None:
    print(port ?? 0)
fn take_list(ports: list[Port]) -> None:
    print(ports)
"""
LINE = HEAD.count("\n") + 2
PARAMETERS = "n: int32, p: Port, s: Small, ps: list[Port], ns: list[int32], maybe: Option[Port], several: any[int32], ports: any[Port]"
NO_CHECK = "Cannot use int32 as Port without a check"
BAD_PORT = "0 is not a valid Port: requires 1 <= value <= 65535"


def reported(tmp_path: Path, body: str) -> list[tuple[str | None, int | None, str]]:
    """The errors of statements; the first statement has line 1."""
    text = "\n    ".join(body.splitlines())
    found = errors(tmp_path, f"{HEAD}fn work({PARAMETERS}) -> None:\n    {text}\n")
    return [(code, line and line - LINE + 1, message) for code, line, message in found]


def of_declaration(tmp_path: Path, source: str) -> list[tuple[str | None, int | None, str]]:
    return errors(tmp_path, source + "\nfn main() -> None:\n    print(1)\n")


@pytest.mark.parametrize(
    "body",
    [
        "let a: Port = 80",
        "let a: Port = 2 * 40",
        "let a: Small = 80\nlet b: Port = a\nlet c: int32 = b",
        "let a: Option[Port] = 80",
        "let a: Port = n > 1 ? 5 : p",
        "let a: Port = maybe ?? 5",
        "let a: Port = maybe ?? p",
        "let a: list[Port] = [1, p, s]\na.append(3)\na.set(0, s)",
        "let a: list[Port] = [...ps, 9]",
        "let a: map[Name, Port] = {'a': 1}\na.set('b', 2)",
        "let a: set[Port] = {1, 2}",
        "let a: Union[Port, string] = n > 1 ? p : 'none'",
        "let a: Result[Port, string] = Ok(5)",
        "let a: Card = Card(Item { price: 1 })",
        "let a: Full = Full(Box { v: 1 })",
        "let a: Pair = Pair((1, 2))",
        "let a: Pair = (1, 2) |> Pair",
        "let a: Box[Port] = Box { v: 5 }",
        "let a: tuple[Port, Name] = (1, 'a')",
        "let a: list[int32] = [...ps]",
        "let a = p\nlet b: Port = a",
        "for q in ps:\n    let a: Port = q",
        "let a = lambda q: Port -> Port => q\nlet b: Port = a(5)",
        "let a: Name = 'eight...'",
        "let a: any[Port] = any(p, s, 5)\nlet b: any[Port] = a\nlet c: any[int32] = any(p, n)",
        "let a: any[Port, string] = any('x', 5, p)",
        "let a: Option[all[Port]] = all(p, 5)",
        "let a: any[any[Port], list[Port]] = any(any(p, 5), [p, 6])",
        "let a: any[tuple[Port, string]] = any((p, 'a'), (3, 'b'))",
        "let a: any[Port] = ports[0]\nfor q in ports:\n    let b: any[Port] = q\nlet c = ports > 1",
        "let a = any(p, n)\nlet b: any[int32] = a",
        "take(any(p, s, 5))\nlet a: all[Port] = all(1, 2)\ntake(a)\nmaybe_take(any(p, 5))\ntake_list(any([p], [5]))",
        "let a = p + 1 == 5 and p > n and ps == ns and p in ns",
    ],
)
def test_values_that_fit(tmp_path: Path, body: str) -> None:
    assert reported(tmp_path, body) == []


@pytest.mark.parametrize(
    ("body", "code", "message"),
    [
        ("let a: Port = 0", "E0401", BAD_PORT),
        ("let a: Port = -5", "E0401", "-5 is not a valid Port: requires 1 <= value <= 65535"),
        ("let a: Port = 1 - 1", "E0401", BAD_PORT),
        ("let a: Small = 2000", "E0401", "2000 is not a valid Small: requires value < 1024"),
        ("let a: Small = 0", "E0401", "0 is not a valid Small: requires 1 <= value <= 65535"),
        ("let a: Name = ''", "E0401", "'' is not a valid Name: requires 0 < len(value) <= 8"),
        ("let a: Port = 1\na := 0", "E0401", BAD_PORT),
        ("let a: Option[Port] = 0", "E0401", BAD_PORT),
        ("let a: Port = maybe ?? 0", "E0401", BAD_PORT),
        ("let a: Port = n > 1 ? p : 0", "E0401", BAD_PORT),
        ("ps.append(0)", "E0401", BAD_PORT),
        ("ps.set(0, 0)", "E0401", BAD_PORT),
        ("ps.insert(0, 0)", "E0401", BAD_PORT),
        ("let a: list[Port] = [1, 0]", "E0401", BAD_PORT),
        ("let a: map[string, Port] = {'a': 0}", "E0401", BAD_PORT),
        ("let a: Result[Port, string] = Ok(0)", "E0401", BAD_PORT),
        ("let a: Box[Port] = Box { v: 0 }", "E0401", BAD_PORT),
        ("let a = lambda q: Port -> Port => 0", "E0401", BAD_PORT),
        ("let a: Port", "E0300", "'a' needs a value: a name of type Port cannot start without one"),
        ("let a: Port = n", "E0300", NO_CHECK),
        ("let a: Port = p + 1", "E0300", NO_CHECK),
        ("let a: Port = -p", "E0300", NO_CHECK),
        ("let a: Port = max(p, p)", "E0300", NO_CHECK),
        ("ps.append(n)", "E0300", NO_CHECK),
        ("ps.append(p * 2)", "E0300", NO_CHECK),
        ("let a: Port = maybe ?? n", "E0300", NO_CHECK),
        ("let a: Port = n > 1 ? p : n", "E0300", NO_CHECK),
        ("let a: list[Port] = [p, n]", "E0300", NO_CHECK),
        ("let a: any[Port] = any(p, n)", "E0300", NO_CHECK),
        ("let a: any[Port] = any(p, 0)", "E0401", BAD_PORT),
        ("let a: any[Port, string] = any('x', 0)", "E0401", BAD_PORT),
        ("let a: any[Port] = any('x')", "E0382", "Junction member type string is not allowed by any[Port]"),
        ("let a: any[Port] = several", "E0300", "Cannot assign any[int32] to any[Port]"),
        ("take(any(p, 0))", "E0401", BAD_PORT),
        ("take(any(p, n))", "E0300", NO_CHECK),
        ("ports++", "E0300", "Cannot assign any[int32] to any[Port]"),
        ("let a: any[Port] = ports + 1", "E0300", "Cannot assign any[int32] to any[Port]"),
        ("take(several)", "E0300", NO_CHECK),
        ("take_list(any([p], [0]))", "E0401", BAD_PORT),
        ("let a: list[Port] = ns", "E0300", "Cannot assign list[int32] to list[Port]"),
        ("let a: list[int32] = ps", "E0300", "Cannot assign list[Port] to list[int32]"),
        ("let a: list[Port] = [...ns, 5]", "E0300", "Cannot assign list[int32] to list[Port]"),
        ("let a: Small = p", "E0300", "Cannot use Port as Small without a check"),
        ("let a: Other = p", "E0300", "Cannot use Port as Other without a check"),
        ("let a: Port = 'x'", "E0300", "Cannot assign string to Port"),
        ("let a: Card = Item { price: 5 }", "E0300", "Cannot use Item as Card without a check"),
        ("let a: Pair = (1, 2)", "E0300", "Cannot use tuple[int32, int32] as Pair without a check"),
        ("p += 1", "E0300", "Cannot assign int32 to Port"),
        ("p++", "E0300", "Cannot assign int32 to Port"),
        ("let a: Port = Port.read(1)", "E0362", "The type 'Port' has no member 'read'"),
        ("let a = Port(1, 2)", "E0306", "'Port' takes one value to check"),
        ("let a = Port.from()", "E0306", "'Port.from' takes one value to check"),
        ("let a = p is Port", "E0323", "Type test requires a union, Option or protocol subject, got int32"),
    ],
)
def test_values_that_do_not_fit(tmp_path: Path, body: str, code: str, message: str) -> None:
    assert reported(tmp_path, body) == [(code, 1 + body.count("\na"), message)]


def test_the_rest_of_a_refined_tuple_is_not_refined(tmp_path: Path) -> None:
    body = "let items = Items((1, 2))\nlet (_, ...rest) = items\nlet a: Items = rest ?? items"
    assert reported(tmp_path, body) == [("E0300", 3, "Cannot assign tuple[int32, ...] to Items")]
    program = f"{HEAD}fn work(items: Items) -> Items:\n    return match items:\n        (...rest,) => rest\n"
    assert errors(tmp_path, program) == [("E0300", LINE + 1, "Cannot use tuple[int32, ...] as Items without a check")]


def test_a_rest_cannot_make_a_refined_record(tmp_path: Path) -> None:
    source = """\
record Wide:
    a: int32
    v: int32
record Box[T]:
    v: T
type Full = Box[int32] where value.v > 0
fn work(wide: Wide) -> Full:
    let Wide { a: _, ...rest: Full } = wide
    return rest
"""
    assert errors(tmp_path, source)[0][0] == "E0376"


@pytest.mark.parametrize(
    ("source", "code", "message"),
    [
        ("type A = A where value > 0", "E0400", "The type 'A' has no end: it is its own base"),
        ("type A = B where value > 0\ntype B = A where value > 1", "E0400", None),
        ("type A = list[int32] where len(value) > 0", "E0400", "A refinement cannot have the base 'list[int32]'"),
        ("type A = Option[int32] where value is None", "E0400", None),
        ("class C:\n    x: int32\ntype A = C where value.x > 0", "E0400", "A refinement cannot have the base 'C'"),
        ("type A = tuple[int32, list[int32]] where true", "E0400", None),
        ("type A = Missing where value > 0", "E0361", "Unknown type 'Missing'"),
        ("type A = int32 where value > 0\ntype A = int32 where value > 1", "E0360", "Type 'A' already declared"),
        ("type A = int32 where value", "E0300", None),
        ("type A = int32 where other > 0", "E0361", None),
        ("fn noisy(n: int32) -> bool:\n    print(n)\n    return true\ntype A = int32 where noisy(value)", None, None),
        ("fn work() -> None:\n    type A = int32 where value > 0", "E0400", None),
        ("type A = int32 where value > 0\nlet low: A = 0", "E0401", "0 is not a valid A: requires value > 0"),
        (
            "type A = int32 where value > 0\nlet u: Union[A, int32] = 5",
            "E0325",
            "Union[int32, A] cannot tell A from int32",
        ),
        ("type A = int32 where value > 0\nextern 'C' fn abs(n: A) -> int32", "E0333", None),
    ],
)
def test_declarations_and_places_that_are_refused(
    tmp_path: Path, source: str, code: str | None, message: str | None
) -> None:
    found = of_declaration(tmp_path, source)
    assert found, source
    if code is not None:
        assert found[0][0] == code
    if message is not None:
        assert found[0][2] == message


def test_overrides_and_protocols_keep_the_exact_type(tmp_path: Path) -> None:
    source = """\
type Port = int32 where value > 0
protocol Opens:
    fn open(self, port: Port) -> Port:
        ...
class Server:
    pub fn open(self, port: Port) -> Port:
        return port
class Home(Server):
    pub override fn open(self, port: int32) -> int32:
        return port
class Other:
    pub fn open(self, port: int32) -> int32:
        return port
let opens: Opens = Server()
let other: Opens = Other()
"""
    assert [(code, line) for code, line, _ in of_declaration(tmp_path, source)] == [("E0377", 9), ("E0305", 15)]


def test_generic_arguments_take_the_refinement_that_the_place_asks_for(tmp_path: Path) -> None:
    source = """\
type Port = int32 where value > 0
fn same[T](x: T) -> T:
    return x
fn work(p: Port, n: int32) -> None:
    let a: Port = same(p)
    let b = same(n)
    let c: Port = same(n)
    let d = same[Port](n)
"""
    assert errors(tmp_path, source) == [("E0300", 7, NO_CHECK), ("E0300", 8, NO_CHECK)]


def test_a_condition_can_list_literals_of_another_width(tmp_path: Path) -> None:
    source = "type Side = int64 where value == any(4, 6, 8)\nfn use(side: Side) -> None:\n    print(side)\n"
    assert errors(tmp_path, f"{source}\nfn main() -> None:\n    use(6)\n") == []


def test_a_type_of_another_module_keeps_its_check(tmp_path: Path) -> None:
    ports = "module ports\nexport type Port = int32 where 0 < value < 9\n"
    source = "from ports import Port\nlet a: Port = 5\nlet b: Port = 10\n"
    assert errors(tmp_path, source, ports=ports) == [("E0401", 3, "10 is not a valid Port: requires 0 < value < 9")]


def test_the_compiled_program_has_the_base_type(tmp_path: Path) -> None:
    source = "type Port = int32 where value > 0\nlet ports: map[Port, list[Port]] = {5: [1]}\n"
    analyses = analyze(tmp_path, source)
    analysis = next(item for item in analyses.values() if "ports" in item["symbols"])
    kind = analysis["symbols"]["ports"].type
    erase_refinements(analyses)
    assert kind == MapType(INT32, CollectionType("list", INT32))


@pytest.mark.parametrize(("literal", "fits"), [("\\n", True), ("\\u{41}", True), ("ab", False), ("\\\\n", False)])
def test_a_literal_is_checked_with_the_text_that_it_stands_for(tmp_path: Path, literal: str, fits: bool) -> None:
    source = f"type One = string where len(value) == 1\n\nfn main() -> None:\n    let one: One = '{literal}'\n"
    assert errors(tmp_path, source) == (
        [] if fits else [("E0401", 4, f"'{literal}' is not a valid One: requires len(value) == 1")]
    )


UNIT = "requires value in ['day', 'month']"


@pytest.mark.parametrize(
    ("condition", "good", "bad"),
    [
        ("string where value in ['a', 'b']", ["'a'", "'b'"], ["'x2'", "''"]),
        ("string where value in {'a', 'b'}", ["'b'"], ["'x2'"]),
        ("string where value not in ['a', 'b']", ["'x2'"], ["'a'"]),
        ("string where 'a' in value", ["'cab'"], ["'x2'"]),
        ("string where value in 'abc'", ["'bc'", "''"], ["'ca'"]),
        ("string where value.len() == 1", ["'é'"], ["'x2'"]),
        ("string where 0 < value.len() <= 2 and value not in ['ab']", ["'x2'"], ["'ab'", "'abc'", "''"]),
        ("string where 'a' <= value < 'c'", ["'a'", "'bz'"], ["'A'", "'c'", "'é'"]),
        ("int32 where value in [1, -2]", ["1", "-2"], ["5", "2"]),
        ("int32 where value in {1, 2}", ["2"], ["5"]),
        ("int32 where value in (1, 2)", ["2"], ["5"]),
        ("int32 where value in (1..4)", ["1", "3"], ["0", "4"]),
        ("int32 where value in (1..=4)", ["1", "4"], ["0", "5"]),
        ("int32 where value in (4..1)", ["4", "2"], ["1", "5"]),
        ("int32 where value in (3..3)", [], ["3"]),
        ("int32 where value not in (1..4)", ["4"], ["2"]),
        ("bool where value in [true]", ["true"], ["false"]),
        ("float32 where value in [1.5, 2.5]", ["1.5"], ["3.5"]),
    ],
)
def test_membership_and_length_of_a_literal(tmp_path: Path, condition: str, good: list[str], bad: list[str]) -> None:
    source = f"type W = {condition}\nfn use(w: W) -> None:\n    print(w)\n"
    calls = "".join(f"    use({literal})\n" for literal in [*good, *bad]) + "    print(1)\n"
    _, _, text = condition.partition(" where ")
    assert errors(tmp_path, f"{source}fn main() -> None:\n{calls}") == [
        ("E0401", 5 + len(good) + index, f"{literal} is not a valid W: requires {text}")
        for index, literal in enumerate(bad)
    ]


ENTERED = """\
from units import TimeUnit
import units as units
class Clock:
    part: TimeUnit = 'day'
    pub fn new(part: TimeUnit):
        self.part := part
    pub fn turn(self, part: TimeUnit) -> None:
        self.part := part
    pub static fn of(part: TimeUnit) -> TimeUnit:
        return part
record Step:
    part: TimeUnit
fn wait(part: TimeUnit = 'day', other: TimeUnit = 'day') -> TimeUnit:
    return part
fn main() -> None:
    let clock = Clock('day')
"""


@pytest.mark.parametrize(
    "line",
    [
        "wait('day')",
        "wait(part='day')",
        "wait('month', 'day')",
        "Clock('day')",
        "clock.turn('day')",
        "Clock.of('day')",
        "print(Step { part: 'day' })",
        "let a: TimeUnit = 'day'",
        "let a: units.TimeUnit = 'day'",
        "let a: Option[TimeUnit] = 'day'",
        "let a: list[TimeUnit] = ['month', 'day']",
        "let a: set[TimeUnit] = {'day'}",
        "let a: map[TimeUnit, int32] = {'day': 1}",
        "let a: map[int32, TimeUnit] = {1: 'day'}",
        "let a: tuple[TimeUnit, int32] = ('day', 1)",
        "let a = TimeUnit('day')",
        "let a = lambda n: int32 -> TimeUnit => 'day'",
    ],
)
def test_every_place_checks_a_value_of_a_list(tmp_path: Path, line: str) -> None:
    units = f"module units\nexport type TimeUnit = string where {UNIT.removeprefix('requires ')}\n"
    assert errors(tmp_path, f"{ENTERED}    {line}\n    print(1)\n", units=units) == []
    found = errors(tmp_path, f"{ENTERED}    {line.replace('day', 'dayz')}\n    print(1)\n", units=units)
    assert found == [("E0401", 17, f"'dayz' is not a valid TimeUnit: {UNIT}")]


@pytest.mark.parametrize(
    ("old", "new", "line"),
    [
        ("part: TimeUnit = 'day'\n", "part: TimeUnit = 'dayz'\n", 4),
        ("fn wait(part: TimeUnit = 'day'", "fn wait(part: TimeUnit = 'dayz'", 13),
        ("self.part := part\n    pub fn turn", "self.part := 'dayz'\n    pub fn turn", 6),
        ("self.part := part\n    pub static", "self.part := 'dayz'\n    pub static", 8),
        ("return part\nrecord", "return 'dayz'\nrecord", 10),
    ],
)
def test_a_declaration_checks_a_value_of_a_list(tmp_path: Path, old: str, new: str, line: int) -> None:
    units = f"module units\nexport type TimeUnit = string where {UNIT.removeprefix('requires ')}\n"
    assert old in ENTERED
    found = errors(tmp_path, ENTERED.replace(old, new), units=units)
    assert found == [("E0401", line, f"'dayz' is not a valid TimeUnit: {UNIT}")]
