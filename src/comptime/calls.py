"""Find the calls that could run at compile time, and evaluate them in an optimized build.

A call qualifies when its function has no effects, its arguments are known scalars or strings, and so is its result.
The value only replaces the call: it is no constant of the program, and a call without a value stays as it is.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, fields, is_dataclass, replace
from typing import Any

from src.analyzer.purity.program import Unit
from src.analyzer.symbols import FunctionSymbol, VariableSymbol
from src.comptime.evaluate import Evaluator, Problem
from src.comptime.names import Site, declaration_of
from src.comptime.runner import Runner
from src.comptime.shapes import describe, scalar_of
from src.comptime.slices import clone
from src.comptime.values import Value, literal
from src.module_graph import ModuleGraph
from src.parser.schema import ASTNode, ASTType

# Counted, so that a build gives the same program on each machine. A step is a function entry or a turn of a loop.
CALL_STEPS = 10_000_000
MODULE_STEPS = 50_000_000
MODULE_CALLS = 256
# The processor time of a module still has a limit, for steps that each take long.
SECONDS = 10.0
# In hexadecimal or as text. A long text would grow the program at each place of the call.
_LARGEST = 4096
_CALLS = {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}


@dataclass(eq=False, slots=True)
class KnownCall:
    module: str
    node: ASTNode  # In the analyzed program.
    site: Site  # In the program as it was parsed.
    # Whether it stands where its value is needed often or at the start: in a loop, or in a `const` of the module.
    repeated: bool

    @property
    def name(self) -> str:
        call = self.site.node
        return f"{call.value}.{call.children[0].value}" if call.type == ASTType.CLASS_MEMBER_ACCESS else str(call.value)


class KnownCalls:
    """Copies a program before its analysis, which rewrites the syntax tree that an evaluation starts from."""

    def __init__(self, graph: ModuleGraph) -> None:
        self._copies: dict[int, ASTNode] = {}
        modules = {name: replace(unit, ast=clone(unit.ast, self._copies)) for name, unit in graph.modules.items()}
        self._graph = replace(graph, modules=modules)

    def find(self, analyses: dict[str, Any]) -> list[KnownCall]:
        """The calls that qualify, in the order of the source. None is a part of another one."""
        originals = {
            id(copy): node
            for analysis in analyses.values()
            for number, node in analysis.typed_nodes.items()
            if (copy := self._copies.get(number)) is not None
        }
        found: dict[int, KnownCall] = {}
        for module, unit in self._graph.modules.items():
            if module.startswith("std."):
                continue
            for node, repeated in _call_nodes(unit.ast.get("body", [])):
                original = originals.get(id(node))
                if original is not None and _qualifies(original, node, analyses[module]):
                    found[id(node)] = KnownCall(module, original, Site(node, module), repeated)
        if not found:
            return []
        self._evaluator = Evaluator(self._graph, None, check=False)
        self._evaluator.read_modules(frozenset(found))
        inside: set[int] = set()
        calls = []
        for names in self._evaluator.modules.values():
            for site in names.sites:
                call = found.get(id(site.node))
                if call is None or not self._is_known(site, analyses, originals):
                    continue
                call.site = site
                calls.append(call)
                inside.update(map(id, site.inner))
        calls = [call for call in calls if id(call.site.node) not in inside]
        return sorted(calls, key=lambda call: _place(call.node))

    def _is_known(self, site: Site, analyses: dict[str, Any], originals: dict[int, ASTNode]) -> bool:
        """Whether the call reads only constants, and a run would give each of them the same value."""
        try:
            part = self._evaluator.checked_slice(site)
        except Problem:
            return False
        declarations = [(site.module, node) for node in site.constants]
        for module, name in part.constants():
            if module.startswith("std."):
                continue
            symbol = analyses[module]["symbols"].get(name)
            if not isinstance(symbol, VariableSymbol) or not self._is_fixed(symbol, analyses[module]):
                return False
            declarations.append((module, declaration_of(self._evaluator.modules[module].items[name].node)))
        for module, node in declarations:
            original = originals.get(id(node))
            purity = analyses[module]["purity"]
            if original is None or purity.program.first_impurity(Unit("", purity.home, (original,))) is not None:
                return False
        return True

    @staticmethod
    def _is_fixed(symbol: VariableSymbol, analysis: Any) -> bool:
        """Whether a constant holds a value, and no part of it changes."""
        if scalar_of(symbol.type) is not None:
            return True
        purity = analysis["purity"].program
        known = describe(symbol.type, analysis["module_record_symbols"]) is not None
        return known and not purity.is_written(purity.variable(symbol))

    def evaluate(self, analyses: dict[str, Any], runner: Runner) -> list[str]:
        """Replace the calls that end with a value within the budget; return a line for each of them."""
        by_module: dict[str, list[KnownCall]] = {}
        for call in self.find(analyses):
            by_module.setdefault(call.module, []).append(call)
        lines = []
        for module, calls in by_module.items():
            steps = MODULE_STEPS
            seconds = SECONDS

            def run(calls: Sequence[KnownCall]) -> Iterator[tuple[KnownCall, Any, dict[str, Any]]]:
                """Run some calls together, or in two parts when one of them keeps the others from running."""
                nonlocal steps, seconds
                if not calls or steps <= 0 or seconds <= 0:
                    return
                try:
                    prepared, kinds = self._evaluator.prepare(module, [call.site for call in calls])
                    outcomes = runner.run(
                        prepared.code, prepared.expressions, seconds, steps=CALL_STEPS, total_steps=steps
                    )
                except (Problem, OSError, RuntimeError):
                    if len(calls) > 1:
                        middle = len(calls) // 2
                        yield from run(calls[:middle])
                        yield from run(calls[middle:])
                    return
                for call, kind, outcome in zip(calls, kinds, outcomes or (), strict=False):
                    steps -= outcome["steps"]
                    seconds -= outcome["seconds"]
                    yield call, kind.shape, outcome

            for call, shape, outcome in run(calls[:MODULE_CALLS]):
                kind = analyses[module]["node_types"].get(id(call.node))
                same = isinstance(shape, str) and shape == scalar_of(kind)
                if same and len(outcome.get("value", "x" * (_LARGEST + 1))) <= _LARGEST:
                    shown = _replace(call.node, shape, outcome["value"], analyses[module])
                    line, column = _place(call.node)
                    filename = self._graph.modules[module].filename
                    lines.append(f"{filename}:{line}:{column}: {call.name}(...) is {shown}")
        return lines


def _place(node: ASTNode) -> tuple[int, int]:
    return (node.token.line, node.token.column) if node.token is not None else (0, 0)


def _qualifies(node: ASTNode, parsed: ASTNode, analysis: Any) -> bool:
    if node.type != parsed.type:
        return False
    call = node
    if node.type == ASTType.CLASS_MEMBER_ACCESS:
        if not node.metadata.get("module_member_call") or len(node.children) != 1:
            return False
        call, parsed = node.children[0], parsed.children[0]
    symbol = call.metadata.get("resolved_symbol")
    if call.type != ASTType.CALL_EXPRESSION or not isinstance(symbol, FunctionSymbol) or symbol.declaration is None:
        return False
    if len(call.children) != len(parsed.children):  # The analysis added an argument.
        return False
    if symbol.type_parameters and not call.metadata.get("type_arguments"):
        return False  # The place of the call can decide its types, and an evaluation does not see that place.
    types = analysis["node_types"]
    arguments = [child.children[0] if child.type == ASTType.NAMED_ARGUMENT else child for child in call.children]
    known = all(scalar_of(types.get(id(part))) is not None for part in (node, *arguments))
    return known and analysis["purity"].call_impurity(node) is None


def _call_nodes(body: list[Any]) -> Iterator[tuple[ASTNode, bool]]:
    """Each call of a parsed module, and whether it is in a loop or in a `const` of the module."""
    pending: list[tuple[Any, bool]] = [
        (node, declaration_of(node).type == ASTType.CONSTANT_DECLARATION) for node in reversed(body)
    ]
    while pending:
        item, repeated = pending.pop()
        if isinstance(item, ASTNode):
            if item.type == ASTType.COMPTIME_EXPRESSION:
                continue
            if item.type == ASTType.PIPE_EXPRESSION:
                # A stage gets one more argument, but its own arguments can hold calls.
                pending += [(part, repeated) for part in item.children[1:] for part in (part.value, part.children)]
                pending.append((item.children[0], repeated))
                continue
            if item.type in _CALLS:
                yield item, repeated
            pending += [(item.value, repeated), (item.metadata, repeated)]
            # The collection of a `for` is computed once; the statements after it run each time.
            start = len(item.value) + 1 if item.type == ASTType.FOR_STATEMENT and isinstance(item.value, list) else 0
            loop = item.type in {ASTType.FOR_STATEMENT, ASTType.LOOP_STATEMENT}
            pending += [(child, repeated or loop and index >= start) for index, child in enumerate(item.children)]
        elif isinstance(item, (list, tuple)):
            pending += [(part, repeated) for part in item]
        elif isinstance(item, dict):
            pending += [(part, repeated) for part in item.values()]
        elif is_dataclass(item) and not isinstance(item, type):
            pending += [(getattr(item, field.name), repeated) for field in fields(item)]


def _replace(node: ASTNode, shape: str, value: Any, analysis: Any) -> str:
    """Turn a call of the analyzed program into its value, which keeps the type and the conversions of the call."""
    found = literal(Value(shape, value), node.token)
    for child in found.children:
        analysis["node_types"][id(child)] = analysis["node_types"][id(node)]
        analysis.typed_nodes[id(child)] = child
    node.type, node.value, node.children = found.type, found.value, found.children
    shown = found if not found.children else found.children[0]
    text = f"-{shown.value}" if found.children else str(shown.value)
    return f"'{text}'" if shape == "string" else text


__all__ = ["KnownCall", "KnownCalls"]
