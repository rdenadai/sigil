"""Code that the check accepts and the effect lowering does not; docs/examples/04-expert/20-effects.sl."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.codegen.base import CodegenError
from src.lexer import Lexer
from src.parser import Parser


SOURCE = """effect Ask:
    fn next(k: string) -> string:
        ...
fn work(k: string) -> string & {Ask}:
    print(k)
    assert k != ''
    return perform Ask.next(k)
fn main() -> None:
    let r: string = handle work('k'):
        effect Ask.next(k):
            print(k)
            assert k != ''
            return resume k
"""


@pytest.mark.parametrize(("function", "line"), [("work", 6), ("clause", 9)])
def test_the_error_names_the_line(monkeypatch: pytest.MonkeyPatch, function: str, line: int) -> None:
    # No known form is rejected, so reject the `assert` of one function.
    checked = CodeGenerator._cps_sequence_supported

    def supported(self: CodeGenerator, statements: list, names: set, **options: object) -> bool:
        clause = any(".sigil.effect.request" in name for name in names)
        if clause == (function == "clause"):
            self._cps_checked_statement = statements[1]
            return False
        return checked(self, statements, names, **options)

    monkeypatch.setattr(CodeGenerator, "_cps_sequence_supported", supported)
    analysis = SemanticAnalyzer(Parser(Lexer("main.sl", SOURCE.splitlines()).tokenize()).parse()).analyze()
    with pytest.raises(CodegenError, match=f"^Continuation lowering .* at line {line};"):
        CodeGenerator(analysis).generate()
