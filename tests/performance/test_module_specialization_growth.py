from pathlib import Path

import pytest
from llvmlite import binding

from src.lexer import Lexer
from src.module_compiler import analyze_module_graph, compile_module_graph
from src.module_graph import load_module_graph
from src.parser import ASTType, Parser
from src.specialization import graph as specialization_graph
from src.specialization.discovery import SpecializationDiscovery


def make_graph(tmp_path: Path, width: int):
    provider = []
    root = []
    for i in range(width):
        provider.extend(
            [
                f"export record Box{i}[T]:\n    value: T\n    tag: int32 = {i}\n",
                f"export fn wrap{i}[T](value: T) -> Box{i}[T]:\n    return Box{i}[T] {{ value: value }}\n",
            ]
        )
        (tmp_path / f"use{i}.sl").write_text(
            f"from provider import wrap{i}\nexport fn read() -> int32:\n    return wrap{i}[int32]({i}).tag\n",
            encoding="utf-8",
        )
        root.append(f"import use{i}\n")
    (tmp_path / "provider.sl").write_text("\n".join(provider), encoding="utf-8")
    source = "".join(root) + "fn main() -> None:\n    print(use0.read())\n"
    entry = tmp_path / "main.sl"
    entry.write_text(source, encoding="utf-8")
    ast = Parser(Lexer(filename=entry.name, lines=source.splitlines()).tokenize()).parse()
    return load_module_graph(entry, ast, 10 * 1024 * 1024)


@pytest.mark.performance
@pytest.mark.parametrize("width", [4, 16])
def test_generic_discovery_runs_once_for_the_provider(tmp_path, monkeypatch, width):
    graph = make_graph(tmp_path, width)
    collect = SpecializationDiscovery.collect_generic_function_specializations
    builds = 0

    def count_builds(self):
        nonlocal builds
        builds += 1
        return collect(self)

    monkeypatch.setattr(SpecializationDiscovery, "collect_generic_function_specializations", count_builds)
    analyses = analyze_module_graph(graph, tmp_path)
    assert set(analyses["provider"]["module_generic_specializations"]) == {f"wrap{i}" for i in range(width)}
    assert builds == 1

    builds = 0
    ir = compile_module_graph(graph, analyses)
    binding.parse_assembly(ir).verify()
    assert builds == 1


@pytest.mark.performance
@pytest.mark.parametrize("width", [4, 16])
def test_record_metadata_walks_each_declaration_once(tmp_path, monkeypatch, width):
    graph = make_graph(tmp_path, width)
    walk = specialization_graph._walk_ast_nodes
    visits = 0
    record_type_ids = set()

    def count_record_walks(ast):
        nonlocal visits
        body = ast.get("body", [])
        if len(body) == 1 and body[0].type == ASTType.RECORD_DECLARATION:
            visits += 1
            record_type_ids.add(id(body[0]))
        return walk(ast)

    monkeypatch.setattr(specialization_graph, "_walk_ast_nodes", count_record_walks)
    analyses = analyze_module_graph(graph, tmp_path)
    assert len(record_type_ids) == width
    assert visits == width
    assert record_type_ids <= analyses[graph.root_name]["node_types"].keys()
