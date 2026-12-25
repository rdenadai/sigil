"""Analysis of programs that import the standard modules."""

from pathlib import Path

import pytest

from src.comptime.runner import Runner
from src.lexer import Lexer
from src.module_compiler import analyze_module_graph
from src.module_graph import load_module_graph
from src.parser import Parser


def analyze(tmp_path: Path, source: str, comptime: Runner | None = None, **modules: str) -> tuple:
    """Analyze a program with its local modules; returns the module graph and the analysis of each module."""
    for name, text in modules.items():
        (tmp_path / f"{name}.sl").write_text(text)
    program = tmp_path / "main.sl"
    program.write_text(source)
    graph = load_module_graph(program, Parser(Lexer("main.sl", source.splitlines()).tokenize()).parse())
    return graph, analyze_module_graph(graph, comptime)


def errors(tmp_path: Path, source: str, **modules: str) -> str:
    """Return the messages of a program that does not pass the analysis."""
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, source, **modules)
    return "\n".join(str(error) for error in caught.value.exceptions)
