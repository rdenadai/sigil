"""Work of the compiler for a literal of a refined type whose condition it evaluates.

Coverage program: docs/examples/02-intermediate/32-uuids.sl.
"""

from __future__ import annotations

import cProfile
import subprocess
from pathlib import Path

import pytest

from src import module_compiler
from src.analyzer.refinements.erasure import erase_refinements
from src.comptime.runner import FOLDER, Runner
from src.lexer import Lexer
from src.module_graph import load_module_graph
from src.parser import Parser

PROGRAM = """import std.formats.uuid as uuid

fn main() -> None:
    let id: uuid.Uuid = '6ba7b810-9dad-11d1-80b4-00c04fd4{number:04x}'
    print(id)
"""


def _analyze(folder: Path, number: int) -> None:
    """Analyze a program with a literal of its own, whose answer no earlier build has."""
    source = PROGRAM.format(number=number)
    program = folder / "main.sl"
    program.write_text(source)
    graph = load_module_graph(program, Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse())
    module_compiler.analyze_module_graph(graph, Runner(folder, check=False))
    assert len(list(folder.glob(f"{FOLDER}/*.json"))) == number  # The literal was evaluated.


@pytest.mark.performance
def test_an_evaluation_starts_no_program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Another interpreter would load llvmlite again, which took more time than the rest of the evaluation."""
    _analyze(tmp_path, 1)  # This links the C runtime.

    def refuse(command: object, *_: object, **__: object) -> None:
        raise AssertionError(f"started {command}")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    _analyze(tmp_path, 2)


@pytest.mark.performance
def test_the_refined_types_are_a_small_part_of_an_analysis(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The analysis reads all that it found for the refined types: each type of it once, not once for each place."""
    _analyze(tmp_path, 1)  # This fills the caches that every program shares.
    calls = []

    def counted(analyses: dict) -> None:
        profile.disable()
        with cProfile.Profile() as part:
            erase_refinements(analyses)
        calls.append(sum(entry.callcount for entry in part.getstats()))
        profile.enable()

    monkeypatch.setattr(module_compiler, "erase_refinements", counted)
    with cProfile.Profile() as profile:
        _analyze(tmp_path, 2)
    others = sum(entry.callcount for entry in profile.getstats())
    assert len(calls) == 2  # Of the program, and of what the condition needs.
    assert sum(calls) < 0.4 * others, (calls, others)
