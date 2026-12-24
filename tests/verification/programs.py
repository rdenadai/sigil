"""Analyze a program for the tests of verification."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.lexer import Lexer
from src.main import MAX_INPUT_BYTES
from src.module_compiler import analyze_module_graph
from src.module_graph import ModuleGraph, load_module_graph
from src.parser import Parser


def analyze(tmp_path: Path, source: str) -> tuple[ModuleGraph, dict[str, Any]]:
    path = tmp_path / "program.sl"
    path.write_text(source)
    lines = source.splitlines()
    parser = Parser(Lexer(filename=path.name, lines=lines).tokenize(), lines)
    parser.parse()
    graph = load_module_graph(path, parser.ast, MAX_INPUT_BYTES)
    return graph, analyze_module_graph(graph)
