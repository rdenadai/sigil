"""Work of the compiler for the standard modules: a program pays for the functions that it reaches.

Coverage program: docs/examples/02-intermediate/28d-toml-documents.sl.
"""

from __future__ import annotations

import cProfile
import re
from pathlib import Path

import pytest

from src.lexer import Lexer
from src.module_compiler import analyze_module_graph, compile_module_graph
from src.module_graph import load_module_graph
from src.parser import Parser

STD = Path(__file__).parents[2] / "src" / "std"


def _work(folder: Path, module: str, call: str) -> tuple[int, int, str]:
    """The function calls of the analysis and of the code generation of a program with one call, and its IR."""
    source = f"import std.{module} as {module.split('.')[1]}\n\nfn main() -> None:\n    print({call})\n"
    program = folder / "main.sl"
    program.write_text(source)
    counts, result = [], None
    for _ in range(2):  # The first run fills the caches that every program shares.
        graph = load_module_graph(program, Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse())
        counts.clear()
        with cProfile.Profile() as profile:
            analyses = analyze_module_graph(graph)
        counts.append(sum(entry.callcount for entry in profile.getstats()))
        with cProfile.Profile() as profile:
            result = compile_module_graph(graph, analyses)
        counts.append(sum(entry.callcount for entry in profile.getstats()))
    assert result is not None
    return counts[0], counts[1], result


def _all_functions(domain: str, module: str) -> str:
    """A text with the name of every function and class of a module as `module.name`, which keeps them all in the program."""
    return " ".join(
        f"{module}.{name}"
        for name in re.findall(
            r"^(?:export |pure |async )*(?:fn|class) (\w+)", (STD / domain / f"{module}.sl").read_text(), re.M
        )
    )


@pytest.mark.performance
@pytest.mark.parametrize(
    ("module", "call"), [("formats.toml", "toml.parse('')"), ("files.path", "path.join('a', 'b')")]
)
def test_a_program_pays_for_what_it_uses(tmp_path: Path, module: str, call: str) -> None:
    analysis, generation, ir = _work(tmp_path, module, call)
    names = _all_functions(*module.split("."))
    whole = _work(tmp_path, module, f"'{names}'.len()")
    assert analysis < 0.8 * whole[0] and generation < 0.8 * whole[1] and len(ir) < 0.8 * len(whole[2])


@pytest.mark.performance
def test_the_work_grows_with_the_code(tmp_path: Path) -> None:
    analysis, generation, ir = _work(tmp_path, "formats.json", "json.parse('')")
    more_analysis, more_generation, more_ir = _work(tmp_path, "formats.toml", "toml.parse('')")
    growth = len(more_ir) / len(ir)
    assert growth > 1.5
    assert more_analysis / analysis < 1.4 * growth
    assert more_generation / generation < 1.4 * growth
