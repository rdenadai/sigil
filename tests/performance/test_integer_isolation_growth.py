import pytest

from src.analyzer.symbols import SymbolTable
from src.lexer import Lexer
from src.module_compiler import analyze_module_graph
from src.module_graph import load_module_graph
from src.parser import Parser


@pytest.mark.performance
def test_function_integer_isolation_does_not_rescan_globals(tmp_path, monkeypatch):
    initialize = SymbolTable.__init__
    scanned = 0

    class CountedSymbols(dict):
        def values(self):
            nonlocal scanned
            scanned += len(self)
            return super().values()

    def count_root_scans(self, enclosing_scope=None):
        initialize(self, enclosing_scope)
        if enclosing_scope is None:
            self._symbols = CountedSymbols()

    monkeypatch.setattr(SymbolTable, "__init__", count_root_scans)

    def measure(width):
        nonlocal scanned
        source = "".join(f"let size{i}: int32 = {i}\n" for i in range(width))
        source += "".join(f"fn change{i}() -> None:\n    size{i}++\n" for i in range(width))
        entry = tmp_path / "main.sl"
        entry.write_text(source, encoding="utf-8")
        ast = Parser(Lexer(filename=entry.name, lines=source.splitlines()).tokenize()).parse()
        graph = load_module_graph(entry, ast, 10 * 1024 * 1024)
        scanned = 0
        symbols = analyze_module_graph(graph, tmp_path)[graph.root_name]["symbols"]
        assert all(symbols[f"size{i}"].compile_time_integer == i for i in range(width))
        return scanned

    assert measure(128) <= 5 * measure(32)
