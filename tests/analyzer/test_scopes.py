from src.analyzer.symbols import SymbolTable, VariableSymbol
from src.analyzer.types import INT32, STRING


def test_nested_scope_can_shadow_without_replacing_outer_symbol() -> None:
    outer = SymbolTable()
    outer.define("value", VariableSymbol("value", INT32, is_mutable=True))
    inner = SymbolTable(enclosing_scope=outer)
    inner.define("value", VariableSymbol("value", STRING, is_mutable=True))

    assert inner.lookup("value").type == STRING
    assert outer.lookup("value").type == INT32
    assert inner.contains_local("value")
    assert not outer.contains_local("missing")
