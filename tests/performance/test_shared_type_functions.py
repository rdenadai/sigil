"""The modules of a program share the functions that take and release the values of a type.

Coverage program: docs/examples/02-intermediate/38-linear-algebra.sl.
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest

from src.lexer import Lexer
from src.module_compiler import analyze_module_graph, compile_module_graph
from src.module_graph import load_module_graph
from src.parser import Parser

MODULE = """record Point:
    name: string
    tags: {tags}

export fn work(text: string) -> int64:
    let shared: Union[list[string], int64, string] = text
    let own: Union[Point, int64] = Point {{ name: text, tags: {value} }}
    let found = [shared]
    return found.len()
"""
MAIN = """import first
import second
import third

fn main() -> None:
    print(first.work('a') + second.work('b') + third.work('c'))
"""


@pytest.mark.performance
def test_each_type_has_one_function_to_release_it(tmp_path: Path) -> None:
    # A record of the same name is another type in each module, with other parts to release.
    for name, tags, value in (("first", "string", "'x'"), ("second", "list[string]", "['x']"), ("third", "int32", "1")):
        (tmp_path / f"{name}.sl").write_text(MODULE.format(tags=tags, value=value))
    program = tmp_path / "main.sl"
    program.write_text(MAIN)
    graph = load_module_graph(program, Parser(Lexer("main.sl", MAIN.splitlines()).tokenize()).parse())
    ir = compile_module_graph(graph, analyze_module_graph(graph))
    found = Counter(re.findall(r'^define .*?(\.sigil\.(?:union|typeops)\.[^"]+\.(?:retain|release))"?\(', ir, re.M))
    assert found[".sigil.union.Union[int64, list[string], string].release"] == 1
    points = [name for name in found if name.startswith(".sigil.union.") and "Point" in name and "release" in name]
    assert len(points) == 3
    assert set(found.values()) == {1}


@pytest.mark.performance
def test_a_specialization_adds_no_code_to_the_others(tmp_path: Path) -> None:
    """No object of a `Box[int64]` has the layout of a `Box[string]`, so its operations do not ask for it."""

    def operations(kinds: tuple[str, ...]) -> dict[str, int]:
        source = "from std.data.collections import PersistentVector\n\nfn main() -> None:\n"
        source += "".join(f"    print(PersistentVector[{kind}]([]).len())\n" for kind in kinds)
        program = tmp_path / "main.sl"
        program.write_text(source)
        graph = load_module_graph(program, Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse())
        ir = compile_module_graph(graph, analyze_module_graph(graph))
        return {
            name: body.count("\n")
            for name, body in re.findall(
                r'^define [^@]*@"?([^"\n]*\.sigil\.typeops\.[^"\n]+)"?\((.*?)^}', ir, re.M | re.S
            )
            if "Node" in name and "int64" in name
        }

    alone, among_others = operations(("int64",)), operations(("int64", "string", "bool"))
    assert alone and alone == among_others


@pytest.mark.performance
def test_a_specialization_has_one_set_of_functions(tmp_path: Path) -> None:
    """The layout `Box.int64` and the type `Box[int64]` are one type, in fields, protocols, and methods too."""
    source = """protocol Named:
    fn name(self) -> string

class Box[T]:
    pub items: list[T] = []
    pub inner: Option[Box[T]] = None

    pub fn name(self) -> string:
        return `{self.items}`

fn main() -> None:
    let box = Box[int64]()
    box.inner := Box[int64]()
    let named: Named = box
    print([box] == [box])
    print([named.name()])
"""
    program = tmp_path / "main.sl"
    program.write_text(source)
    graph = load_module_graph(program, Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse())
    ir = compile_module_graph(graph, analyze_module_graph(graph))
    names = set(re.findall(r'^define [^@]*@"?[^"\n(]*\.sigil\.typeops\.(Box[^"\n(]*)"?\(', ir, re.M))
    assert {name.partition("]")[0] for name in names} == {"Box[int64"}
