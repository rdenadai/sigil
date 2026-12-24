"""Analyze a whole program, as the check of `pure` needs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.analyzer.schema import SemanticError
from src.lexer import Lexer
from src.module_compiler import analyze_module_graph
from src.module_graph import load_module_graph
from src.parser import Parser


def analyze(folder: Path, source: str, **modules: str) -> dict[str, Any]:
    """Analyze a program; each keyword gives the source of a module next to it."""
    for name, text in modules.items():
        (folder / f"{name}.sl").write_text(text)
    path = folder / "main.sl"
    path.write_text(source)
    lines = source.splitlines()
    tree = Parser(Lexer(filename="main.sl", lines=lines).tokenize(), lines).parse()
    return analyze_module_graph(load_module_graph(path, tree, 1_000_000))


def errors(folder: Path, source: str, **modules: str) -> list[tuple[str | None, int | None, str]]:
    """The code, line and message of every error of a program."""
    try:
        analyze(folder, source, **modules)
    except ExceptionGroup as group:
        assert all(isinstance(error, SemanticError) for error in group.exceptions)
        return [(error.code, error.line, error.message) for error in group.exceptions]  # type: ignore[attr-defined]
    return []
