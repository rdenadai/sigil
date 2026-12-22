"""Keep src/parser/sigil.ebnf consistent with itself and with the parser."""

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

GRAMMAR = Path(__file__).resolve().parents[2] / "src" / "parser" / "sigil.ebnf"


def _rules() -> dict[str, str]:
    text = re.sub(r"\(\*.*?\*\)", "", GRAMMAR.read_text(), flags=re.S)
    text = re.sub(r'"[^"]*"', '""', text)
    text = re.sub(r"\?[^?]*\?", "", text)
    rules = {}
    for chunk in re.split(r";\s*\n", text):
        if match := re.match(r"\s*([a-z_]+)\s*=(.*)", chunk, flags=re.S):
            rules[match.group(1)] = match.group(2)
    return rules


def _references(body: str) -> set[str]:
    return set(re.findall(r"\b[a-z_]+\b", body))


def test_every_referenced_rule_is_defined():
    rules = _rules()
    undefined = {(name, ref) for name, body in rules.items() for ref in _references(body) if ref not in rules}
    assert not undefined


def test_every_rule_is_reachable_from_program():
    rules = _rules()
    reached, pending = {"program"}, ["program"]
    while pending:
        for ref in _references(rules[pending.pop()]) - reached:
            reached.add(ref)
            pending.append(ref)
    assert set(rules) - reached == set()


@pytest.mark.parametrize(
    "source",
    ["export let (low, high) = (1, 2)\n", "export const LIMIT: int32 = 3\n"],
)
def test_export_accepts_every_variable_declaration(parse: Callable[[str], dict[str, Any]], source: str):
    assert parse(source)["body"][0].value == "declaration"


def test_semicolon_is_not_a_statement_separator(parse: Callable[[str], dict[str, Any]]):
    with pytest.raises(ExceptionGroup):
        parse("fn main() -> None:\n    let x = 1; let y = 2\n")
