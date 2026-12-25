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
