"""Check the literals that enter a refinement type whose condition needs an evaluation.

The analyzer decides a condition that only compares. One that calls a function, or reads a constant, becomes a check
that the program runs. This evaluates it for the literals: one that does not satisfy it is an error, and one that does
needs no check in the program. A literal whose evaluation fails or is not possible keeps its check.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from typing import Any

from src.analyzer.refinements.types import UncheckedLiteral
from src.analyzer.schema import SemanticError, SemanticExceptionGroup
from src.comptime.evaluate import Evaluator
from src.comptime.names import Site, declaration_of, read_expression, read_module
from src.comptime.runner import Runner
from src.comptime.slices import clone, slice_of
from src.comptime.values import VALUE, VALUE_TYPE, set_value
from src.lexer.token import TokenAnnotationTypes, TokenOperator
from src.module_graph import ModuleGraph, attach_filename
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

# Counted, so that a build reports the same literals on each machine. A step is a function entry or a turn of a loop.
CONDITION_STEPS = 10_000_000


class Conditions:
    """Copies a program before its analysis, which rewrites the conditions."""

    def __init__(self, graph: ModuleGraph, runner: Runner, *, check: bool) -> None:
        modules = {name: replace(unit, ast=clone(unit.ast)) for name, unit in graph.modules.items()}
        self._graph = replace(graph, modules=modules)
        self._evaluator = Evaluator(self._graph, runner, check=check, steps=CONDITION_STEPS)

    def check(self, analyzers: Iterable[tuple[str, Any, Any]]) -> None:
        """Evaluate the conditions for the literals of the program, and report those that are not valid."""
        entries = []
        for name, analyzer, unit in analyzers:
            for item in analyzer.unchecked_literals:
                if name.startswith("std."):
                    _trust(item)  # The tests check the literals of the standard library.
                else:
                    entries.append((analyzer, unit, item))
        if not entries:
            return
        self._evaluator.read_modules()
        # The same literal in many places is evaluated once.
        sites: dict[tuple[str, str], list[tuple[ASTNode, Site | None]]] = {}
        for _, _, item in entries:
            if item.key not in sites:
                sites[item.key] = [(clause, self._site(clause, item)) for clause in item.symbol.clauses]
        by_module: dict[str, list[Site]] = {}
        for _, site in (pair for pairs in sites.values() for pair in pairs):
            if site is not None:
                by_module.setdefault(site.module, []).append(site)
        for module, found in by_module.items():
            self._evaluator.evaluate_sites(module, found)
        errors = []
        for analyzer, unit, item in entries:
            broken = next((clause for clause, site in sites[item.key] if _answer(site) is False), None)
            if broken is not None:
                try:
                    analyzer._reject_refined_value(item.node, broken, item.value, item.symbol.name)
                except SemanticError as error:
                    attach_filename(error, unit.filename)
                    errors.append(error)
            elif all(_answer(site) for _, site in sites[item.key]):
                _trust(item)
        if errors:
            raise SemanticExceptionGroup("Semantic analysis errors occurred", errors)

    def _site(self, clause: ASTNode, item: UncheckedLiteral) -> Site | None:
        """The condition of a clause as an expression, with its `value` as a local constant."""
        module = clause.metadata["module"] or self._graph.root_name
        names = self._evaluator.modules[module]
        if not names.items:  # The evaluator does not read the names of a standard module.
            names = read_module(names.unit)
        declaration = declaration_of(names.items[clause.metadata["owner"]].node)
        base = declaration.metadata["base"]
        kind = ASTDeclaration("value", TokenAnnotationTypes.OBJECT, declared_type=base)
        constant = ASTNode(ASTType.CONSTANT_DECLARATION, kind, [_written(item)], clause.token)
        condition = _as_bool(declaration.metadata["where"].children[0])
        site = read_expression(names, condition, constant)
        # The literal can be a `comptime` value of another module.
        self._graph.modules[module].ast["uses_comptime"] = True
        inner = [*site.inner, *(part.node for part in slice_of(self._evaluator.modules, [site]).sites())]
        return site if all(VALUE_TYPE in node.metadata for node in inner) else None


def _trust(item: UncheckedLiteral) -> None:
    """Drop the check of a literal that satisfies its condition."""
    node, literal = item.node, item.literal
    node.type, node.value, node.children, node.metadata = (
        literal.type,
        literal.value,
        literal.children,
        literal.metadata,
    )


def _as_bool(condition: ASTNode) -> ASTNode:
    """`condition ? true : false`: a comparison with `any(...)` gives a junction, which has no value outside a test."""
    answers = [ASTNode(ASTType.BOOLEAN_LITERAL, value, [], condition.token) for value in ("true", "false")]
    return ASTNode(ASTType.TERNARY_EXPRESSION, "?", [condition, *answers], condition.token)


def _answer(site: Site | None) -> bool | None:
    """What the evaluation of a condition gave, or None when it did not end with a value."""
    if site is None or site.node.metadata.get(VALUE_TYPE) != "bool":
        return None
    return site.node.children[0].value == "true"


def _written(item: UncheckedLiteral) -> ASTNode:
    """The literal without what the analysis wrote into it."""
    if type(item.value) is int:
        digits = ASTNode(ASTType.INTEGER_LITERAL, str(abs(item.value)), [], item.literal.token)
        return (
            digits
            if item.value >= 0
            else ASTNode(ASTType.UNARY_EXPRESSION, TokenOperator.MINUS, [digits], digits.token)
        )
    return _plain(item.literal)


def _plain(node: ASTNode) -> ASTNode:
    if node.type == ASTType.COMPTIME_EXPRESSION:
        value = node.metadata[VALUE]
        if isinstance(value.shape, str):
            return _plain(node.children[0])
        known = ASTNode(node.type, None, [], node.token)
        set_value(known, value)
        return known
    return ASTNode(node.type, node.value, [_plain(child) for child in node.children], node.token)


__all__ = ["Conditions"]
