import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


@pytest.mark.performance
def test_class_cycles_are_checked_once_for_each_type(monkeypatch: pytest.MonkeyPatch) -> None:
    validate = SemanticAnalyzer._validate_class_field_cycles
    checked = []

    def record(self, roots, node):
        checked.extend(roots)
        validate(self, roots, node)

    monkeypatch.setattr(SemanticAnalyzer, "_validate_class_field_cycles", record)
    source = "".join(f"fn f{i}(x: int32) -> None:\n    let items: list[int32] = [1, x]\n" for i in range(20))
    ast = Parser(Lexer(filename="main.sl", lines=source.splitlines()).tokenize()).parse()
    SemanticAnalyzer(ast).analyze()

    assert list(map(str, checked)) == ["list[int32]"]
