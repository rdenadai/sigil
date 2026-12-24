"""`try` blocks with their `catch` and `finally`."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.comptime import merged_integer
from src.analyzer.schema import TypeMismatchError
from src.analyzer.shadowing import rename_hidden_names
from src.analyzer.symbols import VariableSymbol
from src.analyzer.types import NONE, ResultType, SemanticType, UnknownType
from src.parser.schema import ASTNode, ASTType


class TryStatementAnalyzerMixin(AnalyzerBase):
    """Checks which errors a `try` block can give and what its clauses do with them."""

    def _visit_TryStatement(self, node: ASTNode) -> None:
        """Analyze protected, catch, and finally blocks in separate scopes."""

        def catches_all(pattern: ASTNode | None) -> bool:
            if pattern is None or pattern.type in {
                ASTType.IDENTIFIER,
                ASTType.IDENTIFIER_PATTERN,
                ASTType.WILDCARD_PATTERN,
            }:
                return True
            if pattern.type == ASTType.BINDING_PATTERN:
                return catches_all(pattern.children[0])
            if pattern.type == ASTType.RESULT_PATTERN and pattern.value == "Err":
                return catches_all(pattern.children[0])
            if pattern.type == ASTType.OR_PATTERN:
                return any(catches_all(child) for child in pattern.children)
            return False

        catches_cleanup_error = self._in_finally and any(
            clause.type == ASTType.CATCH_CLAUSE and catches_all(clause.value) for clause in node.children
        )
        if catches_cleanup_error:
            self._finally_catch_depth += 1
        symbols = self._written_constant_symbols(  # type: ignore[attr-defined]
            [*node.value, *(statement for clause in node.children for statement in clause.children)]
        )
        failures: list[list[int | None]] = []
        frames = getattr(self, "_try_failure_frames", [])
        self._try_failure_frames = frames
        frames.append((symbols, failures))
        try:
            self._visit_try_block(node.value, {})
        finally:
            if catches_cleanup_error:
                self._finally_catch_depth -= 1
            frames.pop()
        success = [symbol.compile_time_integer for symbol in symbols]
        caught_states = []

        if self._function_return_types and isinstance(self._function_return_types[-1], ResultType):
            error_type = self._function_return_types[-1].error
        else:
            error_types = self._try_error_types(node.value)
            error_type = error_types[0] if error_types else UnknownType("unknown Result error")
            if (
                not error_types
                and self._current_function_name != "<handler>"
                and any(clause.type == ASTType.CATCH_CLAUSE for clause in node.children)
            ):
                # Outside a handler clause, no try expression can fail here, so the catch could never run.
                self._raise_error(
                    "catch requires the enclosing function to return Result",
                    node,
                    TypeMismatchError,
                    code="E0300",
                    help="Return a Result from the function, or remove the catch clause",
                )
        for clause in node.children:
            if clause.type == ASTType.CATCH_CLAUSE:
                if failures:
                    for index, symbol in enumerate(symbols):
                        values = [failure[index] for failure in failures]
                        self._set_compile_time_integer(symbol, merged_integer(*values))
                bindings = {}
                if clause.value is not None:
                    if clause.value.type == ASTType.IDENTIFIER:
                        bindings = {clause.value.value: error_type}
                    else:
                        bindings = self._analyze_catch_pattern(clause.value, error_type)
                self._visit_try_block(clause.children, bindings)
                caught_states.append([symbol.compile_time_integer for symbol in symbols])
            else:
                if caught_states or failures:
                    for index, symbol in enumerate(symbols):
                        values = [success[index], *(state[index] for state in caught_states + failures)]
                        self._set_compile_time_integer(symbol, merged_integer(*values))
                previous_finally = self._in_finally
                previous_catch_depth = self._finally_catch_depth
                self._in_finally = True
                if not previous_finally:
                    self._finally_catch_depth = 0
                try:
                    self._visit_try_block(clause.children, {})
                finally:
                    self._in_finally = previous_finally
                    self._finally_catch_depth = previous_catch_depth
                caught_states = []
        if caught_states:
            for index, symbol in enumerate(symbols):
                values = [success[index], *(state[index] for state in caught_states)]
                self._set_compile_time_integer(symbol, merged_integer(*values))
        self._record_type(node, NONE)

    def _visit_try_block(self, statements: list[ASTNode], bindings: dict[str, SemanticType]) -> None:
        """Analyze a protected, catch or finally block in a scope of its own, which first gets the catch bindings."""
        previous_scope = self.current_scope
        scope = self._enter_scope()
        for name, kind in bindings.items():
            scope.define(name, VariableSymbol(name, kind, is_mutable=False, is_initialized=True))
        self._renamed_locals.update(
            rename_hidden_names(
                statements, lambda name: scope.lookup(name) is not None and not scope.contains_local(name)
            )
        )
        for statement in statements:
            self._safe_visit(statement)
        self._leave_scope(previous_scope)

    def _analyze_catch_pattern(self, pattern: ASTNode, error_type: SemanticType) -> dict[str, SemanticType]:
        if pattern.type == ASTType.RESULT_PATTERN:
            if pattern.value != "Err":
                return {}
            return self._analyze_catch_pattern(pattern.children[0], error_type)
        if pattern.type == ASTType.BINDING_PATTERN:
            bindings = self._analyze_catch_pattern(pattern.children[0], error_type)
            self._add_pattern_binding(bindings, str(pattern.value), error_type, pattern)
            return bindings
        if pattern.type == ASTType.OR_PATTERN:
            alternatives = [self._analyze_catch_pattern(child, error_type) for child in pattern.children]
            first = alternatives[0]
            if any(candidate != first for candidate in alternatives[1:]):
                self._raise_error("OR pattern alternatives must define the same bindings", pattern, code="E0376")
            return first
        return self._analyze_pattern(pattern, error_type)

    def _try_error_types(self, nodes: list[ASTNode]) -> list[SemanticType]:
        result: list[SemanticType] = []
        pending = list(nodes)
        while pending:
            current = pending.pop()
            if not isinstance(current, ASTNode):
                continue
            if current.type == ASTType.TRY_EXPRESSION and current.children:
                source_type = self.node_types.get(id(current.children[0]))
                if isinstance(source_type, ResultType) and source_type.error not in result:
                    result.append(source_type.error)
            pending.extend(child for child in current.children if isinstance(child, ASTNode))
        return result


__all__ = ["TryStatementAnalyzerMixin"]
