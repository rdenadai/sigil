"""Which code of the standard modules a program gets, as with docs/examples/02-intermediate/28d-toml-documents.sl."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from src.comptime.runner import Runner
from src.module_compiler import compile_module_graph
from src.module_graph import declaration_of
from src.parser.schema import ASTType
from tests.cli.std_modules import analyze, errors

STD = Path(__file__).parents[2] / "src" / "std"
CODE = {ASTType.FUNCTION_DECLARATION, ASTType.CLASS_DECLARATION}


def _kept(analyses: dict, module: str) -> set[str]:
    """The functions and classes that the program has of a module."""
    nodes = [node for node in map(declaration_of, analyses[module]["body"]) if node.type in CODE]
    names = {node.value if isinstance(node.value, str) else node.value.name for node in nodes}
    return {name for name in names if "$" not in name}


@pytest.mark.parametrize(
    ("domain", "module"),
    # `test_tables` calls natives that only the compiler written in Sigil has.
    sorted(
        (path.parent.name, path.stem)
        for path in STD.glob("*/*.sl")
        if path.stem not in ("core", "document", "test_tables")
    ),
)
def test_every_function_of_a_module_compiles(tmp_path: Path, comptime_folder: Path, domain: str, module: str) -> None:
    """A program has only what it uses, so an error in another function would not show there."""
    declared = re.findall(
        r"^(?:export |pure |async )*(?:fn|class) (\w+)", (STD / domain / f"{module}.sl").read_text(), re.M
    )
    used = " ".join(f"{module}.{name}" for name in declared)
    source = f"import std.{domain}.{module} as {module}\n\nfn main() -> None:\n    print('{used}')\n"
    # Some modules compute their tables with `comptime`.
    graph, analyses = analyze(tmp_path, source, Runner(comptime_folder, check=False))
    assert _kept(analyses, f"std.{domain}.{module}") == set(declared)
    compile_module_graph(graph, analyses)


@pytest.mark.parametrize("module", ["std.chrono.date", "std.numbers.random"])
def test_the_contracts_of_a_class_go_with_it(tmp_path: Path, module: str) -> None:
    graph, analyses = analyze(tmp_path, f"import {module} as given\n\nfn main() -> None:\n    print(1)\n")
    assert _kept(analyses, module) == set()
    compile_module_graph(graph, analyses)


def test_a_class_with_contracts_goes_with_them(tmp_path: Path) -> None:
    graph, analyses = analyze(tmp_path, "import std.chrono.date as date\n\nfn main() -> None:\n    print(1)\n")
    assert _kept(analyses, "std.chrono.date") == set()
    compile_module_graph(graph, analyses)


@pytest.mark.parametrize(
    ("source", "module", "kept"),
    [
        ("import std.files.path as path\n\nfn main() -> None:\n    print(1)\n", "std.files.path", set()),
        ("from std.files.path import extension\n\nfn main() -> None:\n    print(1)\n", "std.files.path", {"extension"}),
        (
            "from std.files.path import extension as cut\n\nfn main() -> None:\n    print(cut('a'))\n",
            "std.files.path",
            {"extension"},
        ),
        (
            "import std.files.path\n\nfn main() -> None:\n    print(`{std.files.path.extension('a')}`)\n",
            "std.files.path",
            {"extension"},
        ),
        (
            "import std.formats.json as json\n\nfn main() -> None:\n    print(json.dump(1))\n",
            "std.formats.document",
            {"is_plain", "add_quoted"},
        ),
        # A name in a private function of the module, and a name in another module.
        (
            "import std.files.fs as fs\n\nfn main() -> None:\n    print(fs.glob('a'))\n",
            "std.files.path",
            {"matches", "join"},
        ),
    ],
)
def test_a_program_has_what_it_names(tmp_path: Path, source: str, module: str, kept: set[str]) -> None:
    _, analyses = analyze(tmp_path, source)
    found = _kept(analyses, module)
    assert kept <= found and (kept or not found)


def test_what_a_module_passes_on_goes_with_its_use(tmp_path: Path) -> None:
    """std.network.http has nothing of its own: its names come from the files in its folder."""
    source = "import std.network.http as http\n\nfn main() -> None:\n    print(http.text('a').status)\n"
    graph, analyses = analyze(tmp_path, source)
    assert _kept(analyses, "std.network.http.server") == _kept(analyses, "std.network.http.client") == set()
    assert "redirect" not in _kept(analyses, "std.network.http.messages")
    compile_module_graph(graph, analyses)


def test_a_word_of_its_own_brings_nothing_of_a_module(tmp_path: Path) -> None:
    """A server as in docs/examples/04-expert/21m-http.sl calls its parameter `request`, as a function of the client."""
    source = (
        "import std.network.http as http\n\n"
        "async fn answer(request: http.Request) -> Result[http.Response, Error]:\n"
        "    return Ok(http.text(request.path()))\n\n"
        "async fn main() -> Result[None, Error]:\n    try await http.serve(answer)\n    return Ok(None)\n"
    )
    graph, analyses = analyze(tmp_path, source)
    assert _kept(analyses, "std.network.http.client") == _kept(analyses, "std.files.gzip") == set()
    compile_module_graph(graph, analyses)


@pytest.mark.parametrize(
    ("arguments", "asks_for_tls"), [("", False), (", port=1", False), (", certificate='a', key='b'", True)]
)
def test_a_server_has_tls_when_it_names_a_certificate(tmp_path: Path, arguments: str, asks_for_tls: bool) -> None:
    source = (
        "import std.network.{0} as http\n\n"
        "{1}fn answer(request: http.Request) -> Result[http.Response, Error]:\n    return Ok(http.text('a'))\n\n"
        "{1}fn main() -> Result[None, Error]:\n    try {2}http.serve(answer{3})\n    return Ok(None)\n"
    )
    for module, start, wait in (("http", "async ", "await "), ("http_sync", "", "")):
        graph, analyses = analyze(tmp_path, source.format(module, start, wait, arguments))
        assert _kept(analyses, "std.network.http.client") == set()
        has_tls = "@sigil_tls_" in str(compile_module_graph(graph, analyses))
        assert has_tls == asks_for_tls


def test_reading_json_needs_no_writer(tmp_path: Path) -> None:
    source = "import std.formats.json as json\n\nfn main() -> None:\n    print(json.parse('')){}\n"
    assert _kept(analyze(tmp_path, source.format(""))[1], "std.formats.json") >= {"Reader", "parse"}
    assert "Writer" not in _kept(analyze(tmp_path, source.format(""))[1], "std.formats.json")
    # The functions that a method of a number calls have no name in the source.
    assert "int32_to_json" in _kept(
        analyze(tmp_path, source.format("\n    print(int32(1).to_json())"))[1], "std.formats.json"
    )


def test_a_derived_record_has_the_functions_that_its_code_calls(tmp_path: Path) -> None:
    """As in docs/examples/02-intermediate/30-sqlite.sl; the compiler writes the calls, so the source has no names."""
    source = "from std.data.sqlite import FromRow\n\n@derive(FromRow)\nrecord One:\n    name: string\n\nfn main() -> None:\n    print(1)\n"
    assert {"field", "string_of"} <= _kept(analyze(tmp_path, source)[1], "std.data.sqlite")


def test_a_class_has_its_methods_of_json_in_a_program_with_documents(tmp_path: Path) -> None:
    source = "import std.chrono.date as date\n{}\nfn main() -> None:\n    print(date.today()){}\n"
    _, analyses = analyze(tmp_path, source.format("", ""))
    assert _kept(analyses, "std.chrono.date").isdisjoint({"parse", "Reader"})
    assert _kept(analyses, "std.formats.json") == set()
    for start, end in (
        ("", "\n    print(date.today().to_json())"),
        ("import std.formats.json as json\n", "\n    print(json.dump(date.today()))"),
        ("import std.formats.toml as toml\n", "\n    print(toml.parse_as[date.Date](''))"),
    ):
        _, analyses = analyze(tmp_path, source.format(start, end))
        assert {"parse", "Reader"} <= _kept(analyses, "std.chrono.date")


@pytest.mark.parametrize(
    ("line", "message"),
    [("path.joined('a')", "Unknown member 'joined' on module"), ("path.split_drive('a')", "module")],
)
def test_the_errors_of_a_wrong_name_stay(tmp_path: Path, line: str, message: str) -> None:
    assert message in errors(tmp_path, f"import std.files.path as path\n\nfn main() -> None:\n    print({line})\n")


def _methods_of(analyses: dict, module: str, name: str) -> set[str]:
    nodes = map(declaration_of, analyses[module]["body"])
    (found,) = (node for node in nodes if node.type == ASTType.CLASS_DECLARATION and node.value == name)
    return {member.value.fn.name for member in found.children if member.type == ASTType.CLASS_METHOD}


def test_a_class_has_the_methods_that_the_program_names(tmp_path: Path) -> None:
    """As in docs/examples/02-intermediate/38-more-collections.sl. A vtable keeps every method of a specialization."""
    source = (
        "from std.data.collections import SortedMap\n\n"
        "fn main() -> None:\n    let ages = SortedMap[string, int64]()\n    ages.set('Ana', 30)\n    print(ages.len()){}\n"
    )
    module = "std.data.collections.sorted"
    graph, analyses = analyze(tmp_path, source.format(""))
    # The operators and the built-in functions call the methods of the core protocols without their names.
    assert {"new", "set", "len", "contains", "equals", "iter", "get"} <= _methods_of(analyses, module, "SortedMap")
    assert _methods_of(analyses, module, "SortedMap").isdisjoint({"remove", "pop_first", "between", "to_map"})
    # `remove` of a list, in the code of a method that stays, is not the one of the class.
    assert _methods_of(analyses, module, "Branch").isdisjoint({"take", "fill", "join"})
    compile_module_graph(graph, analyses)
    # A method brings what its own code calls, also when only a text of the program names it.
    for line in ("\n    print(ages.pop_first())", "\n    print(`{ages.pop_first()}`)"):
        graph, analyses = analyze(tmp_path, source.format(line))
        assert {"pop_first", "take"} <= _methods_of(analyses, module, "SortedMap")
        assert {"take", "fill", "join"} <= _methods_of(analyses, module, "Branch")
        compile_module_graph(graph, analyses)


def test_a_class_of_the_program_replaces_a_method_that_only_the_module_calls(tmp_path: Path) -> None:
    source = (
        "from std.data.collections import SortedMap\n\n"
        "class Loud(SortedMap[string, int64]):\n"
        "    override pub fn remove(self, key: string) -> Option[int64]:\n"
        "        print(key)\n        return super.remove(key)\n\n"
        "    override pub fn clone(self) -> Self:\n        return self\n\n"
        "fn main() -> None:\n    let ages = Loud()\n    print(ages.pop())\n"
    )
    graph, analyses = analyze(tmp_path, source)
    assert "remove" in _methods_of(analyses, "std.data.collections.sorted", "SortedMap")
    compile_module_graph(graph, analyses)


def test_an_update_in_place_goes_with_the_method_that_it_replaces(tmp_path: Path) -> None:
    source = (
        "from std.data.collections import PersistentVector\n\n"
        "fn main() -> None:\n    let numbers = PersistentVector[int64]([])\n    numbers := numbers.append(1)\n"
    )
    graph, analyses = analyze(tmp_path, source)
    methods = _methods_of(analyses, "std.data.collections", "PersistentVector")
    assert {"append", "append_in_place"} <= methods and not {"set", "set_in_place"} & methods
    assert "append_in_place" in compile_module_graph(graph, analyses)


def test_the_error_for_a_wrong_method_stays(tmp_path: Path) -> None:
    source = "from std.data.collections import Deque\n\nfn main() -> None:\n    Deque[int64]().push(1)\n"
    assert "Unknown member 'push' on 'Deque'" in errors(tmp_path, source)


def test_a_build_has_only_the_code_that_it_reaches(tmp_path: Path) -> None:
    source = (
        "import std.formats.json as json\n\n"
        "extern 'C' fn exported() -> int32:\n    return called()\n\n"
        "fn called() -> int32:\n    return 1\n\n"
        "fn unused() -> int32:\n    return 2\n\n"
        "fn main() -> None:\n    let _ = json.parse('{}')\n"
    )
    whole = compile_module_graph(*analyze(tmp_path, source))
    built = compile_module_graph(*analyze(tmp_path, source), drops_unused=True)
    assert re.search(r"^define .*unused", whole, re.M) and not re.search(r"^define .*unused", built, re.M)
    assert set(re.findall(r'^define (?!internal|private).*@"?(\w+)"?\(', built, re.M)) == {"exported", "main"}
    assert re.search(r"^define internal .*called", built, re.M)
