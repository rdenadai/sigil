"""Flow narrowing of local names after ``is`` type tests and tests for None.

A narrowed name is a ``NarrowedSymbol`` defined in a scope that covers the
narrowed region, so every lookup by name sees the narrowed type. The analyzer
records the same regions on the AST for codegen:

- ``narrow_expr`` on an expression: narrow while emitting it;
- ``narrow_before`` / ``narrow_after`` on a statement: narrow before or after it,
  until the enclosing block ends;
- ``narrow_end`` on an assignment: the name has its declared type again.

Each entry is ``(name, type)``; a ``None`` type ends the narrowing of the name.

An assignment ends the narrowing only on the paths that go through it. The regions it ended are
written down, and start again before the next branch of the same statement. After the statement,
the narrowing is over if it ended on one of the paths that reach that point.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from src.analyzer.contracts.loops import EARLY_CHECKS, checks_of
from src.analyzer.symbols import SymbolTable, VariableSymbol
from src.analyzer.types import SemanticType
from src.analyzer.unions.type_tests import TypeTestAnalyzerMixin, logical_operator
from src.analyzer.unions.writes import assigned_names, pattern_names, repeated_names
from src.parser.schema import ASTNode, ASTType

Facts = dict[str, tuple[VariableSymbol, SemanticType]]
# Names whose narrowing ended, each with the identity of its declared symbol.
Ended = set[tuple[str, int]]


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
        ended = self._ended_regions()
        start = len(ended)
        if hook is None:
            result = super()._safe_visit(node)
        else:
            result = hook(lambda: super(NarrowingAnalyzerMixin, self)._safe_visit(node))
        if len(ended) > start and node.type != ASTType.ASSIGNMENT_EXPRESSION:
            # An assignment inside the statement can run before what follows it.
            names = sorted({name for name, _ in self._ended_since(start) if not self._narrowed(name)})
            if names:
                node.metadata["narrow_after"] = [
                    *((name, None) for name in names),
                    *node.metadata.get("narrow_after", ()),
                ]
        return result

    def _visit_try_block(self, statements: list[ASTNode], bindings: dict[str, SemanticType]) -> None:
        def visit() -> None:
            super(NarrowingAnalyzerMixin, self)._visit_try_block(statements, bindings)  # type: ignore[misc]

        hook = self._narrowing_hooks().pop(id(statements), None)
        if hook is None:
            visit()
        else:
            hook(visit)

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
        self._ended_regions().extend(ended)
        return ended

    # ----- paths: an assignment does not touch the code that cannot run after it -----

    def _ended_regions(self) -> list[tuple[SymbolTable, NarrowedSymbol]]:
        """Return the regions that the assignments on the current path ended, in the order of the source."""
        return self.__dict__.setdefault("_ended_region_list", [])

    def _loop_paths(self) -> list[tuple[int, Ended]]:
        """Return the start of each open loop, and what ended on the paths to its `break` statements."""
        return self.__dict__.setdefault("_loop_path_list", [])

    def _ended_since(self, start: int) -> Ended:
        return {(shadow.name, id(shadow.original)) for _, shadow in self._ended_regions()[start:]}

    def _leave_path(self, start: int) -> Ended:
        """Go back to the point before a branch, where ``start`` regions were ended; return what the branch ended."""
        regions, ended = self._ended_regions(), self._ended_since(start)
        for scope, shadow in regions[start:]:
            scope.define(shadow.name, shadow)
        del regions[start:]
        return ended

    def _join_paths(self, ended: Ended) -> None:
        """End the narrowing that ended on one of the paths that reach this point."""
        for name, root in sorted(ended):
            symbol = self.current_scope.lookup(name)
            if isinstance(symbol, NarrowedSymbol) and id(symbol.original) == root:
                self._end_narrowing(name)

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
        if (test := node.metadata.get("narrow_test")) is not None:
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
        ended: Ended = set()
        start = len(self._ended_regions())
        keys: list[int] = []

        def condition_hook(condition: ASTNode) -> Callable[[Callable[[], Any]], Any]:
            def hook(visit: Callable[[], Any]) -> Any:
                result = self._visit_narrowed(condition, state["negatives"], visit)
                state["positive"], state["negative"] = self._narrowing_facts(condition)
                nonlocal start
                start = len(self._ended_regions())  # what the condition assigns holds in every later branch
                return result

            return hook

        def block_hook(branch: ASTNode, conditional: bool) -> Callable[[Callable[[], Any]], Any]:
            def hook(visit: Callable[[], Any]) -> Any:
                facts = {**state["negatives"], **(state.pop("positive", {}) if conditional else {})}
                result = self._visit_narrowed_block(branch.children, facts, visit)
                left = self._leave_path(start)
                if self._falls_through(branch.children):
                    ended.update(left)
                    paths.append({name: fact for name, fact in facts.items() if (name, id(fact[0])) not in left})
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
        self._join_paths(ended)
        if paths:
            common = {
                name: fact for name, fact in paths[0].items() if all(path.get(name) == fact for path in paths[1:])
            }
            self._narrow_after(node, common)

    def _visit_TryStatement(self, node: ASTNode) -> None:
        hooks = self._narrowing_hooks()
        start = len(self._ended_regions())
        ended: Ended = set()
        assigned: set[str] = set()

        def protected(visit: Callable[[], Any]) -> None:
            visit()
            left = self._leave_path(start)
            if self._falls_through(node.value):
                ended.update(left)
            assigned.update(assigned_names(node.value))

        def clause_hook(clause: ASTNode) -> Callable[[Callable[[], Any]], Any]:
            def hook(visit: Callable[[], Any]) -> None:
                # An error can leave the block at any point, so before or after each assignment.
                self._end_assigned_narrowing(assigned, clause.children[0] if clause.children else clause)
                before = self._ended_since(start)
                visit()
                if clause.type == ASTType.CATCH_CLAUSE:
                    left = self._leave_path(start)
                    assigned.update(assigned_names(clause.children))
                    if self._falls_through(clause.children):
                        ended.update(left)
                else:
                    # It runs on each path, so what it assigns ends the narrowing on all of them.
                    names = assigned_names(clause.children)
                    left = {item for item in self._leave_path(start) if item not in before or item[0] in names}
                    ended.update(left)
                    if self._loop_paths() and ASTType.BREAK_STATEMENT in self._loop_statement_exits(node):  # type: ignore[attr-defined]
                        self._loop_paths()[-1][1].update(left)

            return hook

        hooks[id(node.value)] = protected
        for clause in node.children:
            hooks[id(clause.children)] = clause_hook(clause)
        try:
            super()._visit_TryStatement(node)  # type: ignore[misc]
        finally:
            for block in (node.value, *(clause.children for clause in node.children)):
                hooks.pop(id(block), None)
        self._join_paths(ended)

    def _visit_LoopStatement(self, node: ASTNode) -> None:
        self._end_assigned_narrowing(repeated_names(node, node.children), node)
        # The checks before the test do not know what the test says.
        checks, whole = checks_of(node), node.children
        node.metadata[EARLY_CHECKS], node.children = checks, whole[len(checks) :] if checks else whole
        hooks = self._narrowing_hooks()
        if node.value is not None:
            hooks[id(node.children)] = lambda visit: self._visit_narrowed_block(
                node.children, self._narrowing_facts(node.value)[0], visit
            )
        try:
            left = self._visit_loop(lambda: super(NarrowingAnalyzerMixin, self)._visit_LoopStatement(node))  # type: ignore[misc]
        finally:
            hooks.pop(id(node.children), None)
            node.children = [*checks, *node.children] if checks else whole
            del node.metadata[EARLY_CHECKS]
        self._join_paths(left)
        if node.value is not None and ASTType.BREAK_STATEMENT not in self._loop_body_exits(node.children):  # type: ignore[attr-defined]
            self._narrow_after(node, self._narrowing_facts(node.value)[1])

    def _visit_ForStatement(self, node: ASTNode) -> None:
        start = len(self._ended_regions())
        self._end_assigned_narrowing(repeated_names(node, node.children), node)
        ended = self._ended_regions()[start:]
        source = node.children[len(node.value)]
        if ended:  # the loop reads its source once, before the body
            self._narrowing_hooks()[id(source)] = lambda visit: self._visit_with_shadows(source, ended, visit)
        self._join_paths(self._visit_loop(lambda: super(NarrowingAnalyzerMixin, self)._visit_ForStatement(node)))  # type: ignore[misc]

    def _visit_loop(self, visit: Callable[[], Any]) -> Ended:
        """Visit a loop, and return what ended on the paths that leave it by a `break`."""
        start = len(self._ended_regions())
        self._loop_paths().append((start, set()))
        try:
            visit()
        finally:
            _, ended = self._loop_paths().pop()
            self._leave_path(start)
        return ended

    def _visit_BreakStatement(self, node: ASTNode) -> None:
        super()._visit_BreakStatement(node)  # type: ignore[misc]
        if self._loop_paths():
            start, ended = self._loop_paths()[-1]
            ended.update(self._ended_since(start))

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
        ended: Ended = set()

        def when_true_hook(visit: Callable[[], Any]) -> Any:
            start = len(self._ended_regions())
            result = self._visit_narrowed(when_true, self._narrowing_facts(condition)[0], visit)
            ended.update(self._leave_path(start))
            return result

        hooks[id(when_true)] = when_true_hook
        hooks[id(when_false)] = lambda visit: self._visit_narrowed(
            when_false, self._narrowing_facts(condition)[1], visit
        )
        try:
            result = super()._visit_TernaryExpression(node)  # type: ignore[misc]
            self._join_paths(ended)
            return result
        finally:
            hooks.pop(id(when_true), None)
            hooks.pop(id(when_false), None)

    def _visit_AssignmentExpression(self, node: ASTNode) -> ASTNode:
        target, value = node.children[0], node.children[1]
        if target.type != ASTType.IDENTIFIER or not self._narrowed(str(target.value)):
            return super()._visit_AssignmentExpression(node)  # type: ignore[misc]
        name = str(target.value)
        ended = self._end_narrowing(name)
        node.metadata["narrow_end"] = [name]
        operator = node.token.value if node.token is not None else "="
        hooks = self._narrowing_hooks()
        if operator in {"=", ":="}:
            # The value runs before the store, so it still sees the narrowed name.
            hooks[id(value)] = lambda visit: self._visit_with_shadows(value, ended, visit)
        try:
            return super()._visit_AssignmentExpression(node)  # type: ignore[misc]
        finally:
            hooks.pop(id(value), None)

    def _visit_with_shadows(
        self,
        value: ASTNode,
        ended: list[tuple[SymbolTable, NarrowedSymbol]],
        visit: Callable[[], Any],
    ) -> Any:
        for scope, shadow in ended:
            scope.define(shadow.name, shadow)
        names = sorted({shadow.name for _, shadow in ended})
        value.metadata["narrow_expr"] = [(name, self.current_scope.lookup(name).type) for name in names]  # type: ignore[union-attr]
        try:
            return visit()
        finally:
            for scope, shadow in ended:
                scope.define(shadow.name, shadow.original)  # type: ignore[arg-type]

    def _visit_HandleExpression(self, node: ASTNode) -> ASTNode:
        # A clause runs in the middle of the computation, which reads the new value after a `resume`.
        names = sorted(name for name in assigned_names(node.children[1:]) if self._narrowed(name))
        for name in names:
            self._end_narrowing(name)
        result = super()._visit_HandleExpression(node)  # type: ignore[misc]
        if names:
            node.metadata["narrow_expr"] = [(name, None) for name in names]
        return result

    def _visit_DestructuringAssignment(self, node: ASTNode) -> None:
        self._end_assigned_narrowing(pattern_names(node.children[1]), node)
        super()._visit_DestructuringAssignment(node)  # type: ignore[misc]
