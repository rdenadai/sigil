"""Flow narrowing of local names after ``is`` type tests.

A narrowed name is a ``NarrowedSymbol`` defined in a scope that covers the
narrowed region, so every lookup by name sees the narrowed type. The analyzer
records the same regions on the AST for codegen:

- ``narrow_expr`` on an expression: narrow while emitting it;
- ``narrow_before`` / ``narrow_after`` on a statement: narrow before or after it,
  until the enclosing block ends;
- ``narrow_end`` on an assignment: the name has its declared type again.

Each entry is ``(name, type)``; a ``None`` type ends the narrowing of the name.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from src.analyzer.contracts.loops import EARLY_CHECKS, checks_of
from src.analyzer.symbols import SymbolTable, VariableSymbol
from src.analyzer.types import SemanticType
from src.analyzer.unions.type_tests import TypeTestAnalyzerMixin, logical_operator
from src.parser.schema import ASTNode, ASTType

Facts = dict[str, tuple[VariableSymbol, SemanticType]]


@dataclass(slots=True)
class NarrowedSymbol(VariableSymbol):
    """A local name seen with a narrower type inside the region a type test guards."""

    original: VariableSymbol | None = None


class NarrowingAnalyzerMixin(TypeTestAnalyzerMixin):
    """Apply narrowing facts from type tests to the regions the SEP table lists."""

    # ----- hooks: run a callback when a given node or block is visited -----

    def _narrowing_hooks(self) -> dict[int, Callable[[Callable[[], Any]], Any]]:
        hooks = self.__dict__.get("_narrowing_hook_table")
        if hooks is None:
            hooks = self.__dict__["_narrowing_hook_table"] = {}
        return hooks

    def _safe_visit(self, node: ASTNode) -> Any:
        hook = self._narrowing_hooks().pop(id(node), None)
        if hook is None:
            return super()._safe_visit(node)
        return hook(lambda: super(NarrowingAnalyzerMixin, self)._safe_visit(node))

    def _visit_scoped_children(self, children: list[ASTNode]) -> None:
        hook = self._narrowing_hooks().pop(id(children), None)
        if hook is None:
            super()._visit_scoped_children(children)  # type: ignore[misc]
            return
        hook(lambda: super(NarrowingAnalyzerMixin, self)._visit_scoped_children(children))  # type: ignore[misc]

    # ----- symbols -----

    def _narrowing_root(self, symbol: object) -> VariableSymbol | None:
        """Return the declared symbol behind a local name, or None for globals and non-variables."""
        if isinstance(symbol, NarrowedSymbol):
            return symbol.original
        if not isinstance(symbol, VariableSymbol):
            return None
        scope: SymbolTable | None = self.current_scope
        while scope is not None and scope.symbols.get(symbol.name) is not symbol:
            scope = scope.enclosing_scope
        return symbol if scope is not None and scope.enclosing_scope is not None else None

    def _apply_narrowing(self, facts: Facts) -> list[tuple[str, SemanticType | None]]:
        """Define narrowed symbols in a new scope; the caller leaves it when the region ends."""
        entries: list[tuple[str, SemanticType | None]] = []
        holder = None
        for name, (root, kind) in facts.items():
            current = self.current_scope.lookup(name)
            if self._narrowing_root(current) is not root or current.type == kind:  # type: ignore[union-attr]
                continue
            if holder is None:
                holder = self._enter_scope()
            holder.define(
                name,
                NarrowedSymbol(
                    name,
                    kind,
                    is_mutable=root.is_mutable,
                    is_const=root.is_const,
                    is_initialized=True,
                    codegen_name=root.codegen_name,
                    original=root,
                ),
            )
            entries.append((name, kind))
        return entries

    def _end_narrowing(self, name: str) -> list[tuple[SymbolTable, NarrowedSymbol]]:
        """Give ``name`` its declared type again in every enclosing narrowed region."""
        ended: list[tuple[SymbolTable, NarrowedSymbol]] = []
        scope: SymbolTable | None = self.current_scope
        while scope is not None:
            symbol = scope.symbols.get(name)
            if symbol is not None and not isinstance(symbol, NarrowedSymbol):
                break
            if isinstance(symbol, NarrowedSymbol):
                ended.append((scope, symbol))
                scope.define(name, symbol.original)  # type: ignore[arg-type]
            scope = scope.enclosing_scope
        return ended

    def _end_assigned_narrowing(self, names: set[str], statement: ASTNode) -> None:
        """End narrowing before ``statement`` for the names it writes."""
        names = sorted(name for name in names if self._narrowed(name))  # type: ignore[assignment]
        for name in names:
            self._end_narrowing(name)
        if names:
            statement.metadata.setdefault("narrow_before", []).extend((name, None) for name in names)

    def _narrowed(self, name: str) -> bool:
        return isinstance(self.current_scope.lookup(name), NarrowedSymbol)

    # ----- facts -----

    def _narrowing_facts(self, node: ASTNode | None) -> tuple[Facts, Facts]:
        """Return the facts that hold when a condition is true, and when it is false."""
        if node is None:
            return {}, {}
        if node.type == ASTType.TYPE_TEST and (test := node.metadata.get("narrow_test")) is not None:
            name, root, positive, negative = test
            return (
                {name: (root, positive)} if positive is not None else {},
                {name: (root, negative)} if negative is not None else {},
            )
        operator = logical_operator(node)
        if node.type == ASTType.UNARY_EXPRESSION and operator == "not" and node.children:
            positive, negative = self._narrowing_facts(node.children[0])
            return negative, positive
        if node.type == ASTType.LOGICAL_EXPRESSION and operator in {"and", "or"} and len(node.children) == 2:
            if (known := node.metadata.get("narrow_facts")) is not None:
                return known
            left_positive, left_negative = self._narrowing_facts(node.children[0])
            right_positive, right_negative = self._narrowing_facts(node.children[1])
            if operator == "and":
                return {**left_positive, **right_positive}, {}
            return {}, {**left_negative, **right_negative}
        return {}, {}

    # ----- regions -----

    def _visit_narrowed(self, node: ASTNode, facts: Facts, visit: Callable[[], Any]) -> Any:
        previous = self.current_scope
        entries = self._apply_narrowing(facts)
        try:
            return visit()
        finally:
            self._leave_scope(previous)
            if entries:
                node.metadata["narrow_expr"] = entries

    def _visit_narrowed_block(self, children: list[ASTNode], facts: Facts, visit: Callable[[], Any]) -> Any:
        previous = self.current_scope
        entries = self._apply_narrowing(facts)
        try:
            return visit()
        finally:
            self._leave_scope(previous)
            if entries and children:
                children[0].metadata["narrow_before"] = [*entries, *children[0].metadata.get("narrow_before", [])]

    def _narrow_after(self, statement: ASTNode, facts: Facts) -> None:
        """Narrow the statements after ``statement`` in its block; the block's scope ends the region."""
        entries = self._apply_narrowing(facts)
        if entries:
            statement.metadata["narrow_after"] = entries

    def _falls_through(self, children: list[ASTNode]) -> bool:
        return None in self._loop_body_exits(children)  # type: ignore[attr-defined]

    # ----- visitors -----

    def _visit_ConditionalStatement(self, node: ASTNode) -> None:
        hooks = self._narrowing_hooks()
        state: dict[str, Facts] = {"negatives": {}}
        paths: list[Facts] = []
        keys: list[int] = []

        def condition_hook(condition: ASTNode) -> Callable[[Callable[[], Any]], Any]:
            def hook(visit: Callable[[], Any]) -> Any:
                result = self._visit_narrowed(condition, state["negatives"], visit)
                state["positive"], state["negative"] = self._narrowing_facts(condition)
                return result

            return hook

        def block_hook(branch: ASTNode, conditional: bool) -> Callable[[Callable[[], Any]], Any]:
            def hook(visit: Callable[[], Any]) -> Any:
                facts = {**state["negatives"], **(state.pop("positive", {}) if conditional else {})}
                result = self._visit_narrowed_block(branch.children, facts, visit)
                if self._falls_through(branch.children):
                    assigned = _assigned_names(branch)
                    paths.append({name: fact for name, fact in facts.items() if name not in assigned})
                if conditional:
                    state["negatives"] = {**state["negatives"], **state.pop("negative", {})}
                return result

            return hook

        for branch in node.children:
            conditional = branch.type != ASTType.ELSE_STATEMENT
            if conditional and branch.value is not None:
                hooks[id(branch.value)] = condition_hook(branch.value)
                keys.append(id(branch.value))
            hooks[id(branch.children)] = block_hook(branch, conditional)
            keys.append(id(branch.children))
        try:
            super()._visit_ConditionalStatement(node)  # type: ignore[misc]
        finally:
            for key in keys:
                hooks.pop(key, None)
        if not any(branch.type == ASTType.ELSE_STATEMENT for branch in node.children):
            paths.append(state["negatives"])
        if paths:
            common = {
                name: fact for name, fact in paths[0].items() if all(path.get(name) == fact for path in paths[1:])
            }
            self._narrow_after(node, common)

    def _visit_LoopStatement(self, node: ASTNode) -> None:
        self._end_assigned_narrowing(_assigned_names(node), node)
        # The checks before the test do not know what the test says.
        checks, whole = checks_of(node), node.children
        node.metadata[EARLY_CHECKS], node.children = checks, whole[len(checks) :] if checks else whole
        hooks = self._narrowing_hooks()
        if node.value is not None:
            hooks[id(node.children)] = lambda visit: self._visit_narrowed_block(
                node.children, self._narrowing_facts(node.value)[0], visit
            )
        try:
            super()._visit_LoopStatement(node)  # type: ignore[misc]
        finally:
            hooks.pop(id(node.children), None)
            node.children = [*checks, *node.children] if checks else whole
            del node.metadata[EARLY_CHECKS]
        if node.value is not None and ASTType.BREAK_STATEMENT not in self._loop_body_exits(node.children):  # type: ignore[attr-defined]
            self._narrow_after(node, self._narrowing_facts(node.value)[1])

    def _visit_ForStatement(self, node: ASTNode) -> None:
        self._end_assigned_narrowing(_assigned_names(node), node)
        super()._visit_ForStatement(node)  # type: ignore[misc]

    def _visit_AssertStatement(self, node: ASTNode) -> None:
        super()._visit_AssertStatement(node)  # type: ignore[misc]
        if node.children and "loop" not in node.metadata:
            self._narrow_after(node, self._narrowing_facts(node.children[0])[0])

    def _visit_LogicalExpression(self, node: ASTNode) -> ASTNode:
        operator = logical_operator(node)
        if operator not in {"and", "or"} or len(node.children) != 2:
            return super()._visit_LogicalExpression(node)
        left, right = node.children
        hooks = self._narrowing_hooks()
        hooks[id(right)] = lambda visit: self._visit_narrowed(
            right, self._narrowing_facts(left)[0 if operator == "and" else 1], visit
        )
        # Each operator of a long chain reads the facts of its left side, so they are kept, not computed again.
        node.metadata.pop("narrow_facts", None)
        try:
            result = super()._visit_LogicalExpression(node)
            node.metadata["narrow_facts"] = self._narrowing_facts(node)
            return result
        finally:
            hooks.pop(id(right), None)

    def _visit_TernaryExpression(self, node: ASTNode) -> ASTNode:
        condition, when_true, when_false = node.children
        hooks = self._narrowing_hooks()
        hooks[id(when_true)] = lambda visit: self._visit_narrowed(when_true, self._narrowing_facts(condition)[0], visit)
        hooks[id(when_false)] = lambda visit: self._visit_narrowed(
            when_false, self._narrowing_facts(condition)[1], visit
        )
        try:
            return super()._visit_TernaryExpression(node)  # type: ignore[misc]
        finally:
            hooks.pop(id(when_true), None)
            hooks.pop(id(when_false), None)

    def _visit_AssignmentExpression(self, node: ASTNode) -> ASTNode:
        target, value = node.children[0], node.children[1]
        if target.type != ASTType.IDENTIFIER or not self._narrowed(str(target.value)):
            return super()._visit_AssignmentExpression(node)  # type: ignore[misc]
        name = str(target.value)
        narrowed = self.current_scope.lookup(name)
        ended = self._end_narrowing(name)
        node.metadata["narrow_end"] = [name]
        operator = node.token.value if node.token is not None else "="
        hooks = self._narrowing_hooks()
        if operator in {"=", ":="}:
            # The value runs before the store, so it still sees the narrowed name.
            hooks[id(value)] = lambda visit: self._visit_with_shadows(value, ended, narrowed, visit)
        try:
            return super()._visit_AssignmentExpression(node)  # type: ignore[misc]
        finally:
            hooks.pop(id(value), None)

    def _visit_with_shadows(
        self,
        value: ASTNode,
        ended: list[tuple[SymbolTable, NarrowedSymbol]],
        narrowed: Any,
        visit: Callable[[], Any],
    ) -> Any:
        for scope, shadow in ended:
            scope.define(shadow.name, shadow)
        try:
            return visit()
        finally:
            for scope, shadow in ended:
                scope.define(shadow.name, shadow.original)  # type: ignore[arg-type]
            value.metadata["narrow_expr"] = [(narrowed.name, narrowed.type)]

    def _visit_DestructuringAssignment(self, node: ASTNode) -> None:
        self._end_assigned_narrowing(_pattern_names(node.children[1]), node)
        super()._visit_DestructuringAssignment(node)  # type: ignore[misc]


def _assigned_names(node: ASTNode) -> set[str]:
    """Collect local names an assignment or destructuring assignment writes anywhere under ``node``."""
    names: set[str] = set()
    pending: list[Any] = [node]
    while pending:
        current = pending.pop()
        if isinstance(current, list):
            pending.extend(current)
            continue
        if not isinstance(current, ASTNode):
            continue
        if current.type == ASTType.ASSIGNMENT_EXPRESSION and current.children:
            target = current.children[0]
            if target.type == ASTType.IDENTIFIER:
                names.add(str(target.value))
        elif current.type == ASTType.DESTRUCTURING_ASSIGNMENT and len(current.children) == 2:
            names |= _pattern_names(current.children[1])
        pending.extend(current.children)
        if isinstance(current.value, (ASTNode, list)):
            pending.append(current.value)
    return names


def _pattern_names(pattern: ASTNode) -> set[str]:
    if pattern.type in {ASTType.IDENTIFIER, ASTType.IDENTIFIER_PATTERN}:
        return {str(pattern.value)}
    names: set[str] = set()
    for child in pattern.children:
        if isinstance(child, ASTNode):
            names |= _pattern_names(child)
    return names
