"""The lookup of a symbol by the name that is unique in the whole program."""

from src.analyzer import SemanticAnalyzer
from src.analyzer.symbols import ModuleSymbol, VariableSymbol
from src.analyzer.types import INT32, ClassType


def _variable(name: str, codegen_name: str | None = None) -> VariableSymbol:
    return VariableSymbol(name, INT32, codegen_name=codegen_name or name)


def _module(name: str, *exported: VariableSymbol, private: tuple[VariableSymbol, ...] = ()) -> ModuleSymbol:
    return ModuleSymbol(
        name,
        ClassType(f"module.{name}"),
        members={symbol.name: symbol for symbol in exported},
        codegen_symbols={str(symbol.codegen_name): symbol for symbol in (*exported, *private)},
    )


def test_a_module_that_is_added_later_is_found() -> None:
    # docs/examples/02-intermediate/12-modules-and-imports.sl: the check of the whole program asks the analyzers of its first modules.
    first, second = _variable("limit", "first__limit"), _variable("limit", "second__limit")
    modules = {"first": _module("first", first)}
    analyzer = SemanticAnalyzer({"body": []}, modules=modules)
    assert analyzer._lookup_symbol_by_codegen_name("first__limit") is first
    assert analyzer._lookup_symbol_by_codegen_name("second__limit") is None
    # The names are read once for each number of modules, not in each lookup.
    assert analyzer._module_symbols() is analyzer._module_symbols()
    modules["second"] = _module("second", second)
    assert analyzer._lookup_symbol_by_codegen_name("second__limit") is second


def test_private_and_exported_names_of_nested_modules_are_found() -> None:
    hidden, shown = _variable("hidden", "inner__hidden"), _variable("shown", "inner__shown")
    outer = _module("outer")
    outer.members["inner"] = _module("inner", shown, private=(hidden,))
    analyzer = SemanticAnalyzer({"body": []}, modules={"outer": outer})
    assert analyzer._lookup_symbol_by_codegen_name("inner__hidden") is hidden
    assert analyzer._lookup_symbol_by_codegen_name("inner__shown") is shown


def test_scopes_are_searched_from_the_nearest_and_after_the_modules() -> None:
    imported, outer, inner = _variable("a", "one"), _variable("b", "two"), _variable("c", "two")
    analyzer = SemanticAnalyzer({"body": []}, modules={"first": _module("first", imported)})
    analyzer.current_scope.define("own", _variable("own", "one"))
    analyzer.current_scope.define("b", outer)
    assert analyzer._lookup_symbol_by_codegen_name("two") is outer
    analyzer.current_scope = analyzer.current_scope.child()
    analyzer.current_scope.define("c", inner)
    assert analyzer._lookup_symbol_by_codegen_name("two") is inner
    assert analyzer._lookup_symbol_by_codegen_name("one") is imported
    # A declaration gets its codegen name after it is in its scope.
    inner.codegen_name = "three"
    assert analyzer._lookup_symbol_by_codegen_name("three") is inner
    assert analyzer._lookup_symbol_by_codegen_name("two") is outer
