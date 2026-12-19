"""Effectful method calls on local receivers.

Coverage program: docs/examples/04-expert/20-effects.sl.
"""

from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.codegen import CodeGenerator
from src.codegen.base import CodegenError
from src.lexer import Lexer
from src.parser import Parser

COUNTER = """
effect Log:
    fn note(msg: string) -> None:
        ...

class Counter[T]:
    items: list[T] = []
    fn push(self, v: T) -> int64 & {Log}:
        perform Log.note('push')
        self.items.append(v)
        return len(self.items)
"""


def _generate(source: str) -> str:
    tokens = Lexer("methods.sl", dedent(source).splitlines()).tokenize()
    return CodeGenerator(SemanticAnalyzer(Parser(tokens).parse()).analyze()).generate()


def test_generic_method_on_local_receiver_lowers_its_caller_to_continuations() -> None:
    ir_text = _generate(
        COUNTER
        + """
fn work() -> int64 & {Log}:
    let c = Counter[string]()
    c.push('a')
    return c.push('b')
"""
    )

    assert "sigil__work.effect.call." in ir_text


def test_generic_method_result_bound_to_a_local_lowers_to_continuations() -> None:
    ir_text = _generate(
        COUNTER
        + """
fn work() -> int64 & {Log}:
    let c = Counter[string]()
    let k = c.push('b')
    return k
"""
    )

    assert "sigil__work.effect.call." in ir_text


def test_effectful_method_the_lookup_cannot_see_is_rejected(monkeypatch) -> None:
    monkeypatch.setattr(CodeGenerator, "_runtime_cps_method_signature", lambda self, node: None)

    with pytest.raises(CodegenError, match="Continuation lowering is required for effectful function 'work'"):
        _generate(
            COUNTER
            + """
fn work() -> int64 & {Log}:
    let c = Counter[string]()
    c.push('a')
    return 0
"""
        )


def test_effectful_method_at_the_end_of_a_field_chain_lowers_its_caller() -> None:
    ir_text = _generate(
        COUNTER
        + """
class Shelf:
    pub counter: Counter[string] = Counter[string]()

fn work(s: Shelf) -> int64 & {Log}:
    s.counter.push('a')
    return 0
"""
    )

    assert "sigil__work.effect." in ir_text
