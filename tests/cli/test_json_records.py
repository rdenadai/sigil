"""What `@derive(FromJson, ToJson)`, and the calls of the two protocols, reject.

Coverage program: docs/examples/02-intermediate/28c-json-records.sl.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from src import module_graph
from src.module_compiler import compile_module_graph
from tests.cli.std_modules import analyze

IMPORTS = "import std.formats.json as json\nfrom std.formats.json import FromJson, Json, JsonError, ToJson\n\n"
MAIN = "\nfn main() -> None:\n    {}\n"
REFINED = "type Port = int32 where value > 0\n\n"
PAIR = f"{REFINED}@derive(FromJson, ToJson)\nrecord Box[T]:\n    item: T\n"
CLASS = "class Tag:\n    x: int32\n    fn new(self, x: int32):\n        self.x = x\n"


def _problems(tmp_path: Path, source: str) -> list[str]:
    """The errors of a program, each with its note and its help."""
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, source)
    return [f"{error} {error.note} {error.help}" for error in caught.value.exceptions]


@pytest.mark.parametrize(
    ("source", "field", "note"),
    [
        ("@derive(FromJson)\nrecord A:\n    a: set[int32]\n", "a", "JSON has no form for a value of type set[int32]"),
        ("@derive(ToJson)\nrecord A:\n    x: int32\n    a: map[int32, bool]\n", "a", "type map[int32, bool]"),
        ("@derive(ToJson)\nrecord A[T]:\n    a: list[tuple[T, T]]\n", "a", "type tuple[T, T]"),
        ("record B:\n    x: int32\n\n@derive(ToJson)\nrecord A:\n    b: list[B]\n", "b", "'B' does not derive it"),
        ("@derive(ToJson)\nrecord B:\n    x: int32\n\n@derive(FromJson)\nrecord A:\n    b: B\n", "b", "'B' does not"),
        (f"{PAIR}\n@derive(FromJson)\nrecord A:\n    b: Box[Port]\n", "b", "does not check the condition"),
    ],
)
def test_a_field_without_the_protocol_is_one_error(tmp_path: Path, source: str, field: str, note: str) -> None:
    [found] = _problems(tmp_path, IMPORTS + source + MAIN.format("print(1)"))
    assert f"the field '{field}' does not have it" in found
    assert note in found


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("@derive(ToJson)\nclass A:\n    a: int32 = 1\n", "A class cannot derive ToJson"),
        ("@derive(FromJson)\nenum A:\n    B\n    C\n", "An enum cannot derive FromJson"),
        ("@derive(ToJson, ToJson)\nrecord A:\n    a: int32\n", "'ToJson' is already in this @derive"),
        ("@derive(ToJson)\nrecord A[T: ToJson & ToJson]:\n    a: T\n", "Bound 'ToJson' is repeated"),
        ("@derive(FromJson)\nrecord A:\n    a: int32 = 'x'\n", "Cannot assign string to int32"),
        ("@derive(FromJson)\nrecord A:\n    a: Nope\n", "Unknown type 'Nope'"),
        ("@derive(FromJson)\nrecord A:\n    a: list[A]\n", "Recursive record field involving 'A'"),
    ],
)
def test_wrong_derives_are_one_error(tmp_path: Path, source: str, message: str) -> None:
    [found] = _problems(tmp_path, IMPORTS + source + MAIN.format("print(1)"))
    assert message in found


def test_the_protocols_need_an_import(tmp_path: Path) -> None:
    [found] = _problems(tmp_path, "@derive(FromJson)\nrecord A:\n    a: int32\n" + MAIN.format("print(1)"))
    assert "'FromJson' cannot be derived" in found
    assert "from std.formats.json import FromJson" in found


@pytest.mark.parametrize(
    ("source", "line", "message"),
    [
        ("record B:\n    x: int32\n", "json.dump(B { x: 1 })", "Add `@derive(ToJson)` to 'B'"),
        (CLASS, "json.dump(Tag(1))", "Declare `fn to_json(self) -> Json` in 'Tag'"),
        (CLASS, "json.parse_as[Tag]('1')", "Declare `static fn from_json(value: Json) -> Result[Self, JsonError]`"),
        (
            f"{CLASS}    pub fn to_json(self) -> string:\n        return 'x'\n",
            "json.dump(Tag(1))",
            "'Tag.to_json' is not `fn to_json(self) -> Json`",
        ),
        (REFINED, "json.parse_as[Port]('1')", "does not check the condition"),
        (REFINED, "json.parse_as[list[Port]]('1')", "does not check the condition"),
        (PAIR, "json.parse_as[Box[Port]]('1')", "does not check the condition"),
        ("", "json.parse_as[tuple[int32, int32]]('1')", "JSON has no form for a value of type tuple[int32, int32]"),
        ("", "json.parse_as('1')", "Could not infer type parameter 'T'"),
        ("", "(1, 2).to_json()", "to_json"),
        (
            "@derive(ToJson)\nrecord B:\n    x: int32\n\nfn f(value: ToJson) -> None:\n    print(1)\n",
            "f(B { x: 1 })",
            "Take the value with a type parameter: [T: ToJson]",
        ),
    ],
)
def test_wrong_uses_are_errors(tmp_path: Path, source: str, line: str, message: str) -> None:
    assert message in str(_problems(tmp_path, IMPORTS + source + MAIN.format(f"let value = {line}")))


def test_a_pure_function_can_use_what_is_derived(tmp_path: Path) -> None:
    source = f"""{IMPORTS}{REFINED}@derive(FromJson, ToJson)
record Box[T]:
    items: list[T]

@derive(FromJson, ToJson)
record Server:
    ports: list[Port] = [80]
    box: Box[Option[int32]]
    invariant ports.len() > 0

pure fn read(text: string) -> Result[Server, JsonError]:
    return json.parse_as[Server](text)

pure fn write(server: Server) -> Result[string, JsonError]:
    return json.dump(server)
"""
    analyze(tmp_path, source + MAIN.format("print(1)"))
    loud = "\nfn start() -> int32:\n    print('x')\n    return 1\n"
    source = source.replace("    box:", "    more: int32 = start()\n    box:") + loud
    assert "'read' is declared pure" in str(_problems(tmp_path, source + MAIN.format("print(1)")))


def test_a_date_can_be_a_field(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A record holds no object, but those of `std.chrono.date` never change. This class stands for the one of that module.
    library = tmp_path / "std"
    shutil.copytree(module_graph.STD_MODULE_ROOT, library)
    (library / "chrono/date.sl").write_text(
        """module std.chrono.date

from std.formats.json import Json, JsonError

export class Date:
    zone: string

    fn new(self, zone: string):
        self.zone = zone

    pub static fn from_json(value: Json) -> Result[Date, JsonError]:
        return Ok(Date(string(value)))

    pub fn to_json(self) -> Json:
        return self.zone
"""
    )
    monkeypatch.setattr(module_graph, "STD_MODULE_ROOT", library)
    source = f"""from std.chrono.date import Date
{IMPORTS}
@derive(FromJson, ToJson)
record Order:
    created: Date
    sent: Option[Date]
    days: list[Date] = []
"""
    line = "print(json.dump(try json.parse_as[Order]('{}')))\n    return Ok(None)"
    main = MAIN.format(line).replace("None:", "Result[None, Error]:")
    compile_module_graph(*analyze(tmp_path, source + main))


@pytest.mark.parametrize("line", ["number.to_json()", "int32.from_json(None)"])
def test_the_methods_need_the_module(tmp_path: Path, line: str) -> None:
    source = f"fn main() -> None:\n    let number: int32 = 4\n    let value = {line}\n"
    assert "int32" in str(_problems(tmp_path, source))
    # A record brings them along, and the module of the record has the import.
    shapes = "module shapes\nfrom std.formats.json import ToJson\n@derive(ToJson)\nexport record Point:\n    x: int32\n"
    source = "from shapes import Point\nfn main() -> None:\n    print([Point { x: 1 }].to_json())\n"
    compile_module_graph(*analyze(tmp_path, source, shapes=shapes))


def test_the_error_of_a_type_says_what_is_missing(tmp_path: Path) -> None:
    source = "record B:\n    x: int32\n"
    [found] = _problems(tmp_path, IMPORTS + source + MAIN.format("print(json.parse_as[list[B]]('1'))"))
    assert "Add `@derive(FromJson)` to 'B'" in found
