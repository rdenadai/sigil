"""Analyze programs whose `comptime` expressions run, with one C runtime library for the whole test run."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from src.analyzer.schema import SemanticError
from src.comptime.runner import Runner
from src.lexer import Lexer
from src.module_compiler import analyze_module_graph
from src.module_graph import ModuleGraph, load_module_graph
from src.parser import Parser

# Constructors of a runner by the temporary folder of the test run, which all of its processes share.
NEEDS_POSIX = os.name != "posix"


def graph_of(folder: Path, source: str, **modules: str) -> ModuleGraph:
    for name, text in modules.items():
        (folder / f"{name}.sl").write_text(text)
    path = folder / "main.sl"
    path.write_text(source)
    lines = source.splitlines()
    tree = Parser(Lexer(filename="main.sl", lines=lines).tokenize(), lines).parse()
    return load_module_graph(path, tree, 1_000_000)


def errors(
    folder: Path, runner: Runner | None, source: str, *, check: bool = False, optimize: bool = False, **modules: str
) -> list[SemanticError]:
    """The errors of a program, in the order that they are reported."""
    try:
        analyze_module_graph(graph_of(folder, source, **modules), runner, check=check, optimize=optimize)
    except ExceptionGroup as group:
        assert all(isinstance(error, SemanticError) for error in group.exceptions)
        return list(group.exceptions)  # type: ignore[arg-type]
    return []


def constants(folder: Path, runner: Runner, source: str, **modules: str) -> dict[str, Any]:
    """The literal of each module constant of an analyzed program, as its text or the bytes of its elements."""
    graph = graph_of(folder, source, **modules)
    body = analyze_module_graph(graph, runner)[graph.root_name]["body"]
    found = {}
    for node in body:
        if node.type == "ConstantDeclaration":
            value = node.children[0]
            found[node.value.name] = value.metadata.get("comptime_data", value.value)
    return found
